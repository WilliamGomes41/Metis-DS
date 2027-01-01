"""Inject one faulty assessment at the native archive read boundary in a disposable test."""
from copy import deepcopy
from dataclasses import replace


def inject_assessment(monkeypatch, envelope):
    from src.workflows.formation_task_store_v1 import FormationTaskStore

    original = FormationTaskStore.formation_assessment_input
    replay = deepcopy(envelope['semantic_replay'])
    archive = envelope['_document_inputs']['replay']['archive_id']

    def read(store, header):
        assessment = original(store, header)
        if assessment.archive_id == archive:
            return replace(assessment, replay=replay)
        return assessment

    monkeypatch.setattr(FormationTaskStore, 'formation_assessment_input', read)
    original_archive = FormationTaskStore.read_processing_archive

    def read_archive(store, reference, **kwargs):
        value = original_archive(store, reference, **kwargs)
        if reference['archive_id'] == archive:
            value['identity'] = deepcopy(replay['identity'])
        return value

    monkeypatch.setattr(FormationTaskStore, 'read_processing_archive', read_archive)


def change_checkpoint(monkeypatch, console, sid, change):
    store = type(console.workflow_document_store)
    original = store.processing_command_input

    def read(self, header, **kwargs):
        result = original(self, header, **kwargs)
        if header['snapshot_id'] == sid:
            change(result['processing_attempts'][-1]['diagnostic'])
        return result

    monkeypatch.setattr(store, 'processing_command_input', read)
