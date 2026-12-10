"""Portable lab profiles and deployment previews for the current driver."""

from collections import Counter
from difflib import unified_diff
from hashlib import sha256

import yaml
from pydantic import BaseModel, ConfigDict, Field, JsonValue, model_validator

from anl4.domain.models import CranSite, GNodeB, NetworkFunction, Slug, UE
from anl4.domain.scenario import generate, load_scenario
from anl4.faults.catalog import CATALOG
from anl4.orchestrator.expansion import append_ues, expand, remove_expansion, trim_ues
from anl4.orchestrator.reconcile import managed


class CellDesign(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: Slug
    ues: int = Field(ge=1, le=2000)


class CranDesign(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: Slug
    cell_sites: int = Field(ge=0, le=2000)
    upfs: int = Field(ge=0, le=100)
    gnbs: list[CellDesign] = Field(max_length=2000)


class LabProfile(BaseModel):
    model_config = ConfigDict(extra="forbid")
    format_version: int = Field(default=1, ge=1, le=1)
    name: Slug
    description: str = Field(default="", max_length=2000)
    network_design: list[CranDesign] = Field(min_length=1, max_length=256)
    deployment_target: Slug = "laptop"
    fault_scenarios: list[str] = Field(default_factory=lambda: list(CATALOG), max_length=100)
    chaos: dict[str, JsonValue] = Field(default_factory=lambda: {"enabled": False})
    autonomy: dict[str, JsonValue] = Field(default_factory=lambda: {"level": 3})
    harness: dict[str, JsonValue] = Field(default_factory=lambda: {"id": "deep-agents"})

    @model_validator(mode="after")
    def unique_ids(self):
        if self.name in {"capture", "preview", "import"}:
            raise ValueError("This name is reserved by the profile API")
        crans = [site.id for site in self.network_design]
        gnbs = [gnb.id for site in self.network_design for gnb in site.gnbs]
        if len(set(crans)) != len(crans) or len(set(gnbs)) != len(gnbs):
            raise ValueError("C-RAN and gNodeB IDs must be unique")
        return self


def dump_profile(profile):
    return yaml.safe_dump(profile.model_dump(mode="json"), sort_keys=False)


def load_profile(content):
    data = yaml.safe_load(content)
    if isinstance(data, dict) and "format_version" not in data:
        data["format_version"] = 1
    return LabProfile.model_validate(data)


def profile_diff(before, after):
    return "".join(unified_diff(dump_profile(before).splitlines(keepends=True),
                                dump_profile(after).splitlines(keepends=True),
                                fromfile=before.name, tofile=after.name))


def capture_design(document):
    counts = Counter(entity.gnb_id for entity in document.entities if isinstance(entity, UE))
    groups = []
    for cran in sorted((e for e in document.entities if isinstance(e, CranSite)), key=lambda site: site.id):
        sites = {e.id for e in document.entities if e.kind == "cell_site" and e.cran_site_id == cran.id}
        gnbs = [{"id": gnb.id, "ues": counts[gnb.id]} for gnb in document.entities
                if isinstance(gnb, GNodeB) and gnb.cell_site_id in sites and counts[gnb.id]]
        upfs = sum(isinstance(e, NetworkFunction) and e.nf_type == "UPF" and e.site_id == cran.id
                   for e in document.entities)
        groups.append({"id": cran.id, "cell_sites": len(sites), "upfs": upfs, "gnbs": gnbs})
    return groups


def templates():
    baseline = capture_design(generate(load_scenario("dev-small")))
    baseline[0]["gnbs"] += [{"id": "gnb-profile-a", "ues": 3}, {"id": "gnb-profile-b", "ues": 2}]
    baseline[0]["cell_sites"] = 3
    result = [LabProfile(name="dev-small", description="Eight UEs on the laptop shared core.",
                         network_design=baseline)]
    for name, sites in (("metro-10", 10), ("regional-25", 25), ("national-100", 100)):
        design = [CranDesign(id=f"cran-{i+1}", cell_sites=10, upfs=1,
                             gnbs=[CellDesign(id=f"gnb-{i+1}-{j+1}", ues=10) for j in range(10)])
                  for i in range(sites)]
        result.append(LabProfile(name=name, description=f"Planning template with {sites} C-RAN sites.",
                                 deployment_target="linux-vm", network_design=design))
    return {profile.name: profile for profile in result}


def deployment_preview(profile, document, revision, version):
    baseline = generate(load_scenario("dev-small")) if not document.entities else document
    actual = [gnb for site in capture_design(baseline) for gnb in site["gnbs"]]
    old = {gnb["id"]: gnb["ues"] for gnb in actual}
    target = {gnb.id: gnb.ues for site in profile.network_design for gnb in site.gnbs}
    managed_ids = {e.id for e in baseline.entities if isinstance(e, GNodeB) and managed(e)}
    fixed = {key: count for key, count in old.items() if key not in managed_ids}
    actual_crans = capture_design(baseline)
    crans = profile.network_design
    blockers = []
    if profile.deployment_target != "laptop" or baseline.scenario != "us-dev-small":
        blockers.append("The current driver applies profiles only to the laptop shared core.")
    if len(crans) != 1 or len(actual_crans) != 1 or crans[0].id != actual_crans[0]["id"]:
        blockers.append("The current driver deploys one existing C-RAN. Save multi-C-RAN designs for the managed core.")
    elif crans[0].upfs != actual_crans[0]["upfs"] or crans[0].cell_sites != len(crans[0].gnbs):
        blockers.append("Apply requires the existing UPF count and one cell site per gNodeB.")
    if any(target.get(key) != count for key, count in fixed.items()):
        blockers.append("Keep the Compose gNodeB and its existing UE count.")
    if len(target.keys() - fixed.keys()) > 60 or sum(target.values()) - sum(fixed.values()) > 2000:
        blockers.append("The laptop driver supports 60 managed gNodeBs and 2,000 managed UEs.")
    if any(len(key) > 60 for key in target.keys() - fixed.keys()):
        blockers.append("Managed gNodeB IDs must be 60 characters or fewer.")
    # The current reconciler changes network inventory only.
    defaults = LabProfile(name=profile.name, network_design=crans)
    if any(getattr(profile, field) != getattr(defaults, field)
           for field in ("fault_scenarios", "chaos", "autonomy", "harness")):
        blockers.append("This driver cannot apply custom fault, chaos, autonomy, or harness settings.")
    changes = [{"gnb": key, "from_ues": old.get(key), "to_ues": target.get(key),
                "action": "create" if key not in old else "remove" if key not in target else "resize"}
               for key in sorted(old.keys() | target.keys()) if old.get(key) != target.get(key)]
    desired = None
    if not blockers:
        try:
            desired = apply_design(baseline, old, target, managed_ids)
        except ValueError as error:
            blockers.append(str(error))
    token = sha256(f"{revision}:{version}:{dump_profile(profile)}".encode()).hexdigest()
    return {"inventory_revision": revision, "profile_version": version, "token": token,
            "blockers": blockers, "changes": changes, "total_ues": sum(target.values()),
            "total_gnbs": len(target)}, desired


def apply_design(document, old, target, managed_ids):
    for gnb in sorted(managed_ids - target.keys()):
        document = remove_expansion(document, gnb)
    for gnb, count in target.items():
        if gnb not in old:
            document = expand(document, gnb, count)
        elif count > old[gnb]:
            document = append_ues(document, gnb, count - old[gnb])
        elif count < old[gnb]:
            document = trim_ues(document, gnb, count)
    return document
