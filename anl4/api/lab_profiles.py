"""Local operator API for portable, versioned lab profiles."""

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel, Field

from anl4.api.deployments import _edit_expansions
from anl4.api.inventory import etag, revision_header, translate
from anl4.api.security import local_write
from anl4.domain.lab_profiles import LabProfile, capture_design, deployment_preview, dump_profile, load_profile, profile_diff
from anl4.domain.store import InventoryConflict


router = APIRouter(prefix="/api/lab-profiles")
write = [Depends(local_write)]


class ProfileWrite(BaseModel):
    profile: LabProfile
    comment: str = Field(default="", max_length=1000)


class ApplyProfile(BaseModel):
    token: str = Field(pattern=r"^[a-f0-9]{64}$")


def saved(operation, response):
    try:
        result = operation()
    except Exception as error:
        translate(error)
    etag(response, result.version)
    return result


@router.get("")
def list_profiles(request: Request):
    store = request.app.state.lab_profiles
    return {"profiles": store.list(), "active": store.active()}


@router.post("", status_code=201, dependencies=write)
def create_profile(payload: ProfileWrite, request: Request, response: Response):
    return saved(lambda: request.app.state.lab_profiles.save(payload.profile, payload.comment), response)


@router.get("/capture")
def capture(request: Request):
    revision, document = request.app.state.inventory.versioned_document()
    return {"inventory_revision": revision, "network_design": capture_design(document)}


@router.post("/import", status_code=201, dependencies=write)
async def import_profile(request: Request, response: Response):
    content = bytearray()
    async for chunk in request.stream():
        content.extend(chunk)
        if len(content) > 1024 * 1024:
            raise HTTPException(413, "Profile YAML must be at most 1 MiB")
    return saved(lambda: request.app.state.lab_profiles.save(load_profile(bytes(content)), "Imported YAML"),
                 response)


@router.post("/preview", dependencies=write)
def preview_bundle(payload: ProfileWrite, request: Request):
    revision, document = request.app.state.inventory.versioned_document()
    preview, _ = deployment_preview(payload.profile, document, revision, None)
    preview.pop("token")
    return preview


@router.get("/{name}")
def get_profile(name: str, request: Request, response: Response):
    try:
        profile, version = request.app.state.lab_profiles.get(name)
    except Exception as error:
        translate(error)
    etag(response, version)
    return {"profile": profile, "version": version, "template": version == 0}


@router.put("/{name}", dependencies=write)
def update_profile(name: str, payload: ProfileWrite, request: Request, response: Response,
                   expected: int = Depends(revision_header)):
    return saved(lambda: request.app.state.lab_profiles.save(payload.profile, payload.comment, name, expected),
                 response)


@router.delete("/{name}", status_code=204, dependencies=write)
def delete_profile(name: str, request: Request, expected: int = Depends(revision_header)):
    try:
        request.app.state.lab_profiles.delete(name, expected)
    except Exception as error:
        translate(error)


@router.get("/{name}/versions")
def versions(name: str, request: Request):
    try:
        history = request.app.state.lab_profiles.history(name)
    except Exception as error:
        translate(error)
    return {"versions": [entry.model_dump(exclude={"profile"}) for entry in reversed(history)]}


@router.get("/{name}/versions/{version}")
def version_detail(name: str, version: int, request: Request):
    try:
        profile, number = request.app.state.lab_profiles.get(name, version)
    except Exception as error:
        translate(error)
    return {"profile": profile, "version": number}


@router.get("/{name}/diff")
def compare(name: str, request: Request, start: int = Query(alias="from"), end: int = Query(alias="to")):
    store = request.app.state.lab_profiles
    try:
        before, _ = store.get(name, start)
        after, _ = store.get(name, end)
    except Exception as error:
        translate(error)
    return {"diff": profile_diff(before, after)}


@router.post("/{name}/restore/{version}", dependencies=write)
def restore(name: str, version: int, request: Request, response: Response,
            expected: int = Depends(revision_header)):
    store = request.app.state.lab_profiles
    return saved(lambda: store.save(store.get(name)[0], f"Restored version {version}", name, expected, version),
                 response)


@router.get("/{name}/export")
def export(name: str, request: Request):
    try:
        profile, _ = request.app.state.lab_profiles.get(name)
    except Exception as error:
        translate(error)
    return Response(dump_profile(profile), media_type="application/yaml",
                    headers={"Content-Disposition": f'attachment; filename="{profile.name}.yaml"'})


@router.post("/{name}/plan", dependencies=write)
def plan(name: str, request: Request):
    runtime = request.app.state
    try:
        profile, version = runtime.lab_profiles.get(name)
        revision, document = runtime.inventory.versioned_document()
        preview, _ = deployment_preview(profile, document, revision, version)
    except Exception as error:
        translate(error)
    return preview


@router.post("/{name}/apply", status_code=202, dependencies=write)
async def apply(name: str, payload: ApplyProfile, request: Request, response: Response,
                expected: int = Depends(revision_header)):
    runtime = request.app.state

    def edit(document):
        if runtime.inventory.revision() != expected:
            raise InventoryConflict("The live inventory changed. Preview again before applying.")
        profile, version = runtime.lab_profiles.get(name)
        preview, desired = deployment_preview(profile, document, expected, version)
        if preview["token"] != payload.token:
            raise InventoryConflict("The saved profile changed. Preview again before applying.")
        if preview["blockers"]:
            raise ValueError(" ".join(preview["blockers"]))
        return desired

    return await _edit_expansions(request, response, expected, f"apply lab profile {name}", edit, lab_profile=name)
