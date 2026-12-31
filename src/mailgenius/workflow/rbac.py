"""Role-based access control (RBAC) policy enforcement for workspaces."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum


class Role(str, Enum):
    """Built-in workspace roles ordered from least to most privileged."""

    VIEWER = "viewer"
    MEMBER = "member"
    ADMIN = "admin"
    OWNER = "owner"


class Permission(str, Enum):
    """Fine-grained mailbox and workflow permissions."""

    MAIL_READ = "mail:read"
    MAIL_SEND = "mail:send"
    MAIL_DELETE = "mail:delete"
    WORKFLOW_READ = "workflow:read"
    WORKFLOW_WRITE = "workflow:write"
    WORKFLOW_EXECUTE = "workflow:execute"
    WEBHOOK_MANAGE = "webhook:manage"
    AUDIT_READ = "audit:read"
    RETENTION_MANAGE = "retention:manage"
    MEMBER_MANAGE = "member:manage"
    WORKSPACE_ADMIN = "workspace:admin"


DEFAULT_ROLE_PERMISSIONS: dict[Role, frozenset[Permission]] = {
    Role.VIEWER: frozenset({
        Permission.MAIL_READ,
        Permission.WORKFLOW_READ,
    }),
    Role.MEMBER: frozenset({
        Permission.MAIL_READ,
        Permission.MAIL_SEND,
        Permission.WORKFLOW_READ,
        Permission.WORKFLOW_EXECUTE,
    }),
    Role.ADMIN: frozenset({
        Permission.MAIL_READ,
        Permission.MAIL_SEND,
        Permission.MAIL_DELETE,
        Permission.WORKFLOW_READ,
        Permission.WORKFLOW_WRITE,
        Permission.WORKFLOW_EXECUTE,
        Permission.WEBHOOK_MANAGE,
        Permission.AUDIT_READ,
        Permission.RETENTION_MANAGE,
        Permission.MEMBER_MANAGE,
    }),
    Role.OWNER: frozenset(Permission),
}


class AuthorizationError(PermissionError):
    """Raised when a principal lacks permission for a workspace action."""


@dataclass(frozen=True)
class Principal:
    """User or service account acting inside a workspace."""

    principal_id: str
    email: str
    workspace_roles: dict[str, Role] = field(default_factory=dict)
    explicit_allow: frozenset[Permission] = field(default_factory=frozenset)
    explicit_deny: frozenset[Permission] = field(default_factory=frozenset)

    def role_in(self, workspace_id: str) -> Role | None:
        """Return the principal's role for workspace_id, if assigned."""
        return self.workspace_roles.get(workspace_id)


@dataclass(frozen=True)
class AccessDecision:
    """Auditable outcome of a single RBAC permission check."""

    allowed: bool
    principal_id: str
    workspace_id: str
    permission: Permission
    reason: str


class RBACPolicy:
    """Evaluate workspace permissions with explicit deny precedence."""

    def __init__(
        self,
        role_permissions: dict[Role, frozenset[Permission]] | None = None,
    ) -> None:
        self._role_permissions: dict[Role, frozenset[Permission]] = (
            dict(role_permissions) if role_permissions is not None else dict(DEFAULT_ROLE_PERMISSIONS)
        )

    def effective_permissions(self, principal: Principal, workspace_id: str) -> frozenset[Permission]:
        """Compute the final allowed permission set for principal in workspace_id."""
        role = principal.role_in(workspace_id)
        if role is None:
            return frozenset()
        granted = set(self._role_permissions.get(role, frozenset()))
        granted.update(principal.explicit_allow)
        granted.difference_update(principal.explicit_deny)
        return frozenset(granted)

    def check(
        self,
        principal: Principal,
        workspace_id: str,
        permission: Permission,
    ) -> AccessDecision:
        """Evaluate whether principal holds permission inside workspace_id."""
        role = principal.role_in(workspace_id)
        if role is None:
            return AccessDecision(
                allowed=False,
                principal_id=principal.principal_id,
                workspace_id=workspace_id,
                permission=permission,
                reason=f"no role assigned in workspace '{workspace_id}'",
            )
        if permission in principal.explicit_deny:
            return AccessDecision(
                allowed=False,
                principal_id=principal.principal_id,
                workspace_id=workspace_id,
                permission=permission,
                reason="explicitly denied",
            )
        if permission in principal.explicit_allow:
            return AccessDecision(
                allowed=True,
                principal_id=principal.principal_id,
                workspace_id=workspace_id,
                permission=permission,
                reason="explicitly allowed",
            )
        role_perms = self._role_permissions.get(role, frozenset())
        if permission in role_perms:
            return AccessDecision(
                allowed=True,
                principal_id=principal.principal_id,
                workspace_id=workspace_id,
                permission=permission,
                reason=f"granted by role '{role.value}'",
            )
        return AccessDecision(
            allowed=False,
            principal_id=principal.principal_id,
            workspace_id=workspace_id,
            permission=permission,
            reason=f"role '{role.value}' lacks '{permission.value}'",
        )

    def require(
        self,
        principal: Principal,
        workspace_id: str,
        permission: Permission,
    ) -> None:
        """Raise AuthorizationError if principal lacks the required permission."""
        decision = self.check(principal, workspace_id, permission)
        if not decision.allowed:
            raise AuthorizationError(
                f"Principal '{principal.principal_id}' denied '{permission.value}' "
                f"in workspace '{workspace_id}': {decision.reason}"
            )
