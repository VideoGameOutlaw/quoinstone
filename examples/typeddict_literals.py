"""TypedDict records and Literal types with exhaustive narrowing."""
from typing import Literal, TypedDict, assert_never

Status = Literal["open", "closed", "merged"]


class Issue(TypedDict):
    id: int
    title: str
    status: Status


def badge(status: Status) -> str:
    if status == "open":
        return "green"
    elif status == "closed":
        return "red"
    elif status == "merged":
        return "purple"
    else:
        assert_never(status)


issue: Issue = {"id": 7, "title": "Crash on start", "status": "open"}
reveal_type(issue["status"])
badge(issue["status"])
issue["status"] = "reopened"
broken: Issue = {"id": "8", "title": "Typo"}
