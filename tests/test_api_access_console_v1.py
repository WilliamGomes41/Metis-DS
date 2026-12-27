"""API access settings on the production console and real PostgreSQL authority.

# release-control-evidence: scope/belofte
# release-control-evidence: toegang
# release-control-evidence: slop
# release-control-evidence: releasebewijs
"""
from tests.semantic_fixture_support import bind_fixture_selections
from html import escape
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient

from src.settings.api_access_v1 import (
    ApiAccessConflict, ApiAccessError, ApiAccessStoreError, CredentialIssueResult,
    PostgresApiAccessStore, ProvisionedConsumer,
)
from tests.test_api_access_lifecycle_v1 import _provision


@pytest.fixture
def access(production_console, production_app, complete_postgres, monkeypatch):
    from src import operations_console_app
    store = PostgresApiAccessStore(complete_postgres)
    calls, issued = [], []
    for name in ('provision_consumer', 'set_application_grant', 'issue_credential'):
        real = getattr(store, name)
        def observe(*args, _real=real, _name=name, **kwargs):
            calls.append({'command':_name, **kwargs})
            result = _real(*args, **kwargs)
            if getattr(result, 'credential', None):
                issued.append(result.credential)
            return result
        monkeypatch.setattr(store, name, observe)
    # Reuse the real authority for instrumentation; no synthetic state or writer.
    monkeypatch.setattr(operations_console_app, 'PostgresApiAccessStore', lambda:store)
    console = production_console(processing_binder=bind_fixture_selections,
                                 environment={'METIS_API_ACCESS_STORE':'postgres'})
    console.create_account(username='publisher.carla', password='publisher-secret', roles=['publisher'])
    console.create_account(username='researcher.rik', password='researcher-secret', roles=['researcher'])
    def client(username='publisher.carla', *, environment=None):
        value = TestClient(production_app(console, environment=environment), base_url='https://testserver')
        password = 'publisher-secret' if username=='publisher.carla' else 'researcher-secret'
        assert value.post('/login', data={'username':username,'password':password}, follow_redirects=False).status_code==303
        return value
    def provision():
        item = _provision(store, name='Hospital fixture')
        calls.clear()
        issued.clear()
        return item
    return SimpleNamespace(store=store, console=console, calls=calls, issued=issued, client=client, provision=provision)


def _provision_payload():
    return {'tenant_name':'Hospital A','tenant_content_scope':'RESOURCE_SET',
        'tenant_document_ids':'doc-a\ndoc-b','tenant_scopes':['retrieve','documents:read'],
        'tenant_requests_per_minute':'200','tenant_max_top_k':'10',
        'application_name':'Hospital A EPD','environment':'PRODUCTION',
        'application_content_scope':'RESOURCE_SET','application_document_ids':'doc-a',
        'application_scopes':['retrieve'],'application_requests_per_minute':'100','application_max_top_k':'5'}


def _grant_payload(version):
    return {'expected_version':str(version),'content_scope':'RESOURCE_SET','document_ids':'doc-b',
            'scopes':['retrieve'],'requests_per_minute':'50','max_top_k':'3'}


def _grant_path(item):
    return f'/settings/api-access/tenants/{item.tenant_id}/applications/{item.application_id}/grant'


def test_credential_responses_escape_values_and_disable_caching(access, monkeypatch):
    client = access.client()
    values = tuple(name + """<&"'>""" for name in ("tenant", "app", "credential-id", "fixture-key"))
    for path, data, command, result in (
        ("/settings/api-access/provision", _provision_payload(), "provision_consumer", ProvisionedConsumer),
        ("/settings/api-access/tenants/t/applications/a/credentials", {}, "issue_credential", CredentialIssueResult),
    ):
        monkeypatch.setattr(access.store, command, Mock(return_value=result(*values)))
        response = client.post(path, data=data, follow_redirects=False)
        assert response.status_code == 200
        assert response.headers["cache-control"] == "no-store"
        assert response.headers["pragma"] == "no-cache"
        for value in values:
            assert value not in response.text
            assert response.text.count(escape(value)) == 1
        assert f'<input value="{escape(values[-1])}" readonly>' in response.text


def test_api_access_post_permissions_and_safe_errors(access, monkeypatch):
    publisher = access.client()
    researcher = access.client("researcher.rik")
    anonymous = access.client()
    anonymous.cookies.clear()
    unavailable = access.client(environment={"METIS_API_ACCESS_STORE": "legacy"})
    tenant = "/settings/api-access/tenants/t"
    app = tenant + "/applications/a"
    state = {"expected_version": "1", "target_state": "SUSPEND"}
    secret = "synthetic-key-must-never-leak"
    for path, data, command, invalid_status in (
        ("/settings/api-access/provision", _provision_payload(), "provision_consumer", 400),
        (tenant + "/policy", _grant_payload(1), "set_tenant_entitlement", 400),
        (app + "/grant", _grant_payload(1), "set_application_grant", 400),
        (tenant + "/state", state, "set_tenant_state", 400),
        (app + "/state", state, "set_application_state", 400),
        (app + "/credentials", {}, "issue_credential", 400),
        (app + "/credentials/c/revoke", {}, "revoke_credential", 404),
    ):
        operation = Mock(side_effect=ApiAccessError(secret))
        monkeypatch.setattr(access.store, command, operation)
        for client, status in ((anonymous, 401), (researcher, 403), (unavailable, 503)):
            response = client.post(path, data=data, follow_redirects=False)
            assert response.status_code == status and secret not in response.text, path
            operation.assert_not_called()
        errors = [(ApiAccessError, invalid_status), (ApiAccessStoreError, 503)]
        if "expected_version" in data:
            errors.append((ApiAccessConflict, 409))
        for error, status in errors:
            operation.reset_mock()
            operation.side_effect = error(secret)
            response = publisher.post(path, data=data, follow_redirects=False)
            operation.assert_called_once()
            assert response.status_code == status, path
            assert secret not in response.text and "Bewaar deze API-key nu" not in response.text


def test_settings_exposes_api_access_directly(access):
    client = access.client()
    response = client.get('/settings')
    assert response.status_code==200
    assert 'href="/settings/api-access"' in response.text
    assert 'href="/settings/technical"' not in response.text
    assert client.get('/settings/technical', follow_redirects=False).status_code == 404


def test_publisher_can_provision_consumer_and_secret_is_only_in_issue_response(access):
    client = access.client()
    response = client.post('/settings/api-access/provision', data=_provision_payload())
    assert response.status_code==200 and response.headers['cache-control']=='no-store'
    [secret] = access.issued
    assert secret in response.text and 'na deze pagina niet opnieuw getoond' in response.text
    assert len(access.calls)==1
    assert access.calls[0]['tenant_document_ids']==['doc-a','doc-b']
    assert access.calls[0]['application_document_ids']==['doc-a']
    listing = client.get('/settings/api-access')
    assert listing.status_code==200 and 'Hospital A EPD' in listing.text and secret not in listing.text
    assert len(access.store.list_consumers())==1


def test_new_status_scope_requires_explicit_selection_on_both_grants(access):
    from html.parser import HTMLParser

    class Defaults(HTMLParser):
        def __init__(self):
            super().__init__()
            self.boxes = {}

        def handle_starttag(self, tag, attributes):
            attrs = dict(attributes)
            if tag == "input" and attrs.get("type") == "checkbox":
                self.boxes[(attrs.get("name"), attrs.get("value"))] = "checked" in attrs

    response = access.client().get("/settings/api-access")
    assert response.status_code == 200
    defaults = Defaults()
    defaults.feed(response.text)
    for name in ("tenant_scopes", "application_scopes"):
        assert defaults.boxes[(name, "retrieve")] is True
        assert defaults.boxes[(name, "publication-references:check")] is False


def test_non_publisher_cannot_provision_api_access(access):
    response = access.client('researcher.rik').post('/settings/api-access/provision', data=_provision_payload())
    assert response.status_code==403
    assert access.calls==[] and access.store.list_consumers()==[]


def test_publisher_can_change_application_grant_through_existing_settings_surface(access):
    item = access.provision()
    actor = next(a['account_id'] for a in access.console.list_accounts() if a['username']=='publisher.carla')
    for version in (1,2):
        access.store.set_application_grant(actor_id=actor, tenant_id=item.tenant_id, application_id=item.application_id,
            expected_version=version, content_scope='RESOURCE_SET', document_ids=['doc-a'], scopes=['retrieve'],
            requests_per_minute=101-version,max_top_k=5)
    access.calls.clear()
    response = access.client().post(_grant_path(item),data=_grant_payload(3),follow_redirects=False)
    assert response.status_code==303
    [call] = access.calls
    assert call['command']=='set_application_grant'
    assert call['tenant_id']==item.tenant_id and call['application_id']==item.application_id
    assert call['expected_version']==3 and call['document_ids']==['doc-b']
    assert access.store.list_consumers()[0]['application_policy_version']==4


def test_stale_console_policy_edit_returns_conflict_instead_of_overwriting(access):
    item = access.provision()
    before = access.store.list_consumers()
    response = access.client().post(_grant_path(item),data=_grant_payload(2))
    assert response.status_code==409 and 'intussen gewijzigd' in response.text
    assert access.store.list_consumers()==before


def test_rotated_credential_response_is_one_time_and_non_cacheable(access):
    item = access.provision()
    client = access.client()
    response = client.post(f'/settings/api-access/tenants/{item.tenant_id}/applications/{item.application_id}/credentials')
    assert response.status_code==200 and response.headers['cache-control']=='no-store'
    [secret] = access.issued
    assert secret in response.text and secret not in client.get('/settings/api-access').text
    assert access.store.authenticate(secret).application_id==item.application_id


def test_non_publisher_cannot_change_existing_application_grant(access):
    item = access.provision()
    before = access.store.list_consumers()
    response = access.client('researcher.rik').post(_grant_path(item),data=_grant_payload(1))
    assert response.status_code==403 and access.calls==[]
    assert access.store.list_consumers()==before


def test_provision_requires_login_before_writing(access):
    with access.client() as client:
        client.cookies.clear()
        response = client.post('/settings/api-access/provision', data=_provision_payload(),
                               follow_redirects=False)
        assert response.status_code == 401
    assert access.calls == []
    assert access.store.list_consumers() == []


def test_restored_application_requires_publisher_reactivation_before_reissue(access, complete_postgres):
    from tests.test_workflow_chain_recovery_v1 import _install_schema
    from tests.test_workflow_access_recovery_v1 import _adapter

    item = access.provision()
    adapter = _adapter(complete_postgres)
    snapshot = adapter.export_state()
    scope = dict(actor_id="publisher-test", tenant_id=item.tenant_id, application_id=item.application_id)
    access.store.revoke_credential(**scope, credential_id=item.credential_id)
    _install_schema(complete_postgres.dsn)
    adapter.restore_state(snapshot)
    path = f"/settings/api-access/tenants/{item.tenant_id}/applications/{item.application_id}"
    activation = {"target_state": "ACTIVATE", "expected_version": 2}
    with access.client("researcher.rik") as researcher:
        assert researcher.post(path + "/state", data=activation).status_code == 403
        assert researcher.post(path + "/credentials").status_code == 403
    with access.client() as publisher:
        listing = publisher.get("/settings/api-access")
        assert listing.status_code == 200 and "SUSPENDED" in listing.text and "REVOKED" in listing.text
        assert publisher.post(path + "/state", data={**activation, "expected_version": 1}).status_code == 409
        assert publisher.post(path + "/credentials").status_code == 400
        assert not access.issued
        assert publisher.post(path + "/state", data=activation, follow_redirects=False).status_code == 303
        assert publisher.post(path + "/credentials").status_code == 200
    [replacement] = access.issued
    assert access.store.authenticate(item.credential) is None
    assert access.store.authenticate(replacement).application_id == item.application_id
    _install_schema(complete_postgres.dsn)
    adapter.restore_state(snapshot)
    fresh = PostgresApiAccessStore(complete_postgres)
    assert fresh.authenticate(item.credential) is None
    assert fresh.authenticate(replacement) is None
    assert fresh.list_consumers()[0]["application_state"] == "SUSPENDED"
