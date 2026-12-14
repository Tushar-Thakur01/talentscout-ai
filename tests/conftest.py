import os


def pytest_configure():
    # Load a local credential file only for explicitly authorized live tests.
    if os.getenv("AUTHORIZE_LIVE_TEST") != "yes":
        os.environ["PYTHON_DOTENV_DISABLED"] = "1"
