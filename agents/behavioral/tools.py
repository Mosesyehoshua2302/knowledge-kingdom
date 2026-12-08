"""Behavioral Specialist tools.
The scope (user_id, session_id) is fixed when the tools are built. retrieve_jd
takes only a query. read_company_brief takes nothing and returns the brief the
Router put in this invocation, so no extra data is read.
"""
from agents.shared.jd_tools import Context, JDTools
__all__ = ["BehavioralTools", "Context"]
class BehavioralTools(JDTools):
    def __init__(self, ctx: Context, brief: dict, retriever=None):
        super().__init__(ctx, retriever)
        self._brief = brief if isinstance(brief, dict) else {}
    def read_company_brief(self) -> dict | None:
        """The company brief from the Router's brief, or None when it is missing."""
        if self._brief.get("company_brief_missing"):
            return None
        company = self._brief.get("company_brief")
        return company if isinstance(company, dict) and company else None
