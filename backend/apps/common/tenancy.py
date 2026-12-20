"""Every query on tenant data must name its organization, or it fails loudly.

    Study.objects.filter(organization=org)      allowed
    org.study_set.all()                         allowed
    Study.objects.get(pk=key)                   raises UnscopedQuery

System jobs that really need every organization use `Model.unscoped`.
"""

from typing import Any, ClassVar, Self

from django.db import models
from django.db.models.lookups import Lookup
from django.db.models.sql.where import WhereNode


class UnscopedQuery(Exception):
    pass


def _names_organization(node: Any) -> bool:
    if isinstance(node, WhereNode):
        # An OR could widen the result beyond one organization, so only AND counts.
        if node.connector == "AND" and not node.negated:
            return any(_names_organization(child) for child in node.children)
        return False
    if isinstance(node, Lookup) and node.lookup_name in ("exact", "in"):
        target = getattr(node.lhs, "target", None)
        return getattr(target, "name", None) == "organization"
    return False


class TenantQuerySet(models.QuerySet[Any]):
    def _require_scope(self) -> None:
        if not _names_organization(self.query.where):
            raise UnscopedQuery(f"{self.model.__name__} query does not name an organization")

    def _fetch_all(self) -> None:
        if self._result_cache is None:
            self._require_scope()
        super()._fetch_all()

    def iterator(self, *args: Any, **kwargs: Any) -> Any:
        self._require_scope()
        return super().iterator(*args, **kwargs)

    def count(self) -> int:
        self._require_scope()
        return super().count()

    def exists(self) -> bool:
        self._require_scope()
        return super().exists()

    def aggregate(self, *args: Any, **kwargs: Any) -> dict[str, Any]:
        self._require_scope()
        return super().aggregate(*args, **kwargs)

    def update(self, **kwargs: Any) -> int:
        self._require_scope()
        return super().update(**kwargs)

    def delete(self) -> tuple[int, dict[str, int]]:
        self._require_scope()
        return super().delete()

    def for_org(self, organization: Any) -> Self:
        return self.filter(organization=organization)


class TenantModel(models.Model):
    organization = models.ForeignKey("accounts.Organization", on_delete=models.PROTECT)

    objects: ClassVar[Any] = TenantQuerySet.as_manager()
    unscoped: ClassVar[models.Manager[Any]] = models.Manager()

    class Meta:
        abstract = True
        # Related lookups such as org.study_set use the scoped manager.
        default_manager_name = "objects"
        base_manager_name = "unscoped"
