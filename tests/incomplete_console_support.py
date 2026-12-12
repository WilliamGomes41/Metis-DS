"""Deliberately incomplete compositions for refusal tests only."""
from src.publication.azure_authoritative_publication_console_v1 import AzureAuthoritativePublicationConsole
from src.publication.durable_publication_console_v1 import DurablePublicationConsole
from src.workflows.workflow_documents_cutover_v1 import _PostgresWorkflowDocumentsMixin
from src.workflows.workflow_identity_postgres_v1 import _PostgresIdentityMixin
from src.workflows.workflow_review_cutover_v1 import _PostgresWorkflowReviewMixin


class IdentityOnly(_PostgresIdentityMixin, DurablePublicationConsole):
    pass


class DocumentsOnly(_PostgresWorkflowDocumentsMixin, IdentityOnly):
    pass


class AzureDocumentsOnly(_PostgresWorkflowDocumentsMixin, _PostgresIdentityMixin, AzureAuthoritativePublicationConsole):
    pass


class WithoutRemainingStore(_PostgresWorkflowReviewMixin, DocumentsOnly):
    pass
