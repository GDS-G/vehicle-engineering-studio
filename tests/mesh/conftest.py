import os

import pytest


@pytest.fixture(scope="session")
def blender():
    if not os.environ.get("VES_BLENDER_PATH"):
        # CI sets VES_REQUIRE_BLENDER, so a broken setup cannot pass as a skip.
        if os.environ.get("VES_REQUIRE_BLENDER"):
            pytest.fail("VES_REQUIRE_BLENDER is set but VES_BLENDER_PATH is not")
        pytest.skip("VES_BLENDER_PATH is not set; see docs/runbooks/blender.md")
