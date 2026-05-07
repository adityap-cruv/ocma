"""
Compatibility shim for older imports.

The active capability router and service implementation now live under
app.routes.capability.services. This module re-exports the router so stale
imports do not break after merges or partial refactors.
"""

from app.routes.capability.services import router

