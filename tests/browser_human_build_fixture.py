"""Empty production composition for the upload-to-human-build browser proof."""
from threading import Event

from src.operations_console_v1 import ConsoleError
from src.workflows import review_card_inputs_postgres_v1 as card_inputs
from tests.browser_postgres_support import browser_application

app = browser_application('human-build')
console = app.state.operations_kernel
console.create_account(username='human.chain', password='human-chain-secret', roles=('researcher', 'reviewer'))

# Hold only the first build after its evidence is sealed, so the browser can
# observe a real intermediate PostgreSQL state before forcing a recoverable stop.
release_first_build = Event()
prepare_activation = card_inputs.prepare_activation
first_build = True


def prepare_browser_activation(*args, **kwargs):
    global first_build
    if first_build:
        first_build = False
        release_first_build.wait(timeout=30)
        raise ConsoleError('processing_timeout')
    return prepare_activation(*args, **kwargs)


card_inputs.prepare_activation = prepare_browser_activation


@app.post('/browser-stop-first-build')
def stop_first_build():
    release_first_build.set()
    return {'released': True}

# #1257: a built card can also be in the retired storage format.
from tests.browser_old_format_support import install_old_format_route
install_old_format_route(app, console)


@app.get('/browser-manifest')
def manifest():
    return {'username': 'human.chain', 'password': 'human-chain-secret'}
