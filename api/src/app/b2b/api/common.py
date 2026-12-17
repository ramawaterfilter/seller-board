"""Permissions shared by the b2b routers: b2b.read reads, b2b.write makes drafts / customers /
imports, b2b.approve approves (never the maker) and posts (maker or checker, after approval;
spec §7.4). CSRF, demo read-only and grants are
enforced by require_permission."""

from app.platform.http.deps import require_permission

READ = require_permission("b2b.read", product="*", market="*")
WRITE = require_permission("b2b.write", product="*", market="*")
APPROVE = require_permission("b2b.approve", product="*", market="*")
