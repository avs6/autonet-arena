"""Post-incident reports and runbook memory."""
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field

from anl4.api.security import operator_write

router = APIRouter()


class SignRequest(BaseModel):
    user: str = Field(min_length=1, max_length=100)


class RunbookRequest(BaseModel):
    title: str = Field(min_length=1, max_length=160)
    fault_class: str = Field(min_length=1, max_length=80)
    summary: str = ""
    actions: list[dict] = Field(min_length=1, max_length=10)


def _reports(request: Request):
    service = getattr(request.app.state, "reports", None)
    if service is None:
        raise HTTPException(503, "The report service is not configured")
    return service


def _runbooks(request: Request):
    store = getattr(request.app.state, "runbooks", None)
    if store is None:
        raise HTTPException(503, "The runbook store is not configured")
    return store


@router.get("/api/assurance/incidents/{incident_id}/report")
def preview_report(incident_id: str, request: Request):
    try:
        return _reports(request).build(incident_id)
    except KeyError as error:
        raise HTTPException(404, "Unknown incident") from error


@router.post("/api/assurance/incidents/{incident_id}/report",
             dependencies=[Depends(operator_write)])
def sign_report(incident_id: str, payload: SignRequest, request: Request):
    try:
        return _reports(request).build(incident_id, signed_by=payload.user)
    except KeyError as error:
        raise HTTPException(404, "Unknown incident") from error


@router.get("/api/reports")
def list_reports(request: Request):
    return _reports(request).list()


@router.get("/api/reports/{incident_id}.md", response_class=PlainTextResponse)
def get_report_markdown(incident_id: str, request: Request):
    text = _reports(request).markdown(incident_id)
    if text is None:
        raise HTTPException(404, "No report for that incident")
    return PlainTextResponse(text, media_type="text/markdown; charset=utf-8")


@router.get("/api/reports/{incident_id}")
def get_report(incident_id: str, request: Request):
    report = _reports(request).get(incident_id)
    if report is None:
        raise HTTPException(404, "No report for that incident")
    return report


@router.get("/api/runbooks")
def list_runbooks(request: Request, fault: str | None = None):
    store = _runbooks(request)
    return store.match(fault) if fault else store.list()


@router.post("/api/runbooks", status_code=201, dependencies=[Depends(operator_write)])
def create_runbook(payload: RunbookRequest, request: Request):
    try:
        runbook = _runbooks(request).create(payload.title, payload.fault_class,
                                            payload.actions, payload.summary)
    except ValueError as error:
        raise HTTPException(422, str(error)) from error
    return runbook.as_dict()


@router.post("/api/assurance/incidents/{incident_id}/runbook",
             dependencies=[Depends(operator_write)])
def learn_runbook(incident_id: str, request: Request):
    reports = _reports(request)
    try:
        report = reports.build(incident_id, signed_by="operator")
    except KeyError as error:
        raise HTTPException(404, "Unknown incident") from error
    learned = report.get("learned_runbook")
    if learned is None:
        raise HTTPException(422, "Only a correct, successful incident can teach a runbook")
    return learned