"""Insert a new synthetic document through the operational storage contract."""


def admit_test_document(store, *, envelope, objects=None, expected_revision=None):
    return store.write_bundle(
        envelope=dict(envelope, processing_storage="task-v1"),
        document_storage_admission=True,
        objects=objects,
        expected_revision=expected_revision,
    )
