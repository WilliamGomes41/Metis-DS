"""Empty production composition for the upload-to-human-build browser proof."""
from tests.browser_postgres_support import browser_application

app = browser_application('human-build')
console = app.state.operations_kernel
console.create_account(username='human.chain', password='human-chain-secret', roles=('researcher', 'reviewer'))

# #1257: a built card can also be in the retired storage format.
from tests.browser_old_format_support import install_old_format_route
install_old_format_route(app, console)


@app.get('/browser-manifest')
def manifest():
    return {'username': 'human.chain', 'password': 'human-chain-secret'}
