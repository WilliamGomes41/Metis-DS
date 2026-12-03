"""Browser fixture with one card in the retired pre-042 storage format; never a product route (#1257)."""
from tests.browser_annotation_suggestions_fixture import app
from tests.browser_old_format_support import install_old_format_route

install_old_format_route(app, app.state.operations_kernel)
