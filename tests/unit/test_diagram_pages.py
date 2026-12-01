import re
import tomllib
from pathlib import Path

from code_factory.app import MODULES
from code_factory.delivery.service import STEPS as DELIVERY_STEPS
from code_factory.follower.service import STEPS as FOLLOWER_STEPS

ROOT = Path(__file__).resolve().parents[2]
DIAGRAMS = ROOT / "docs" / "diagrams"


def _blocks(page: str) -> list[str]:
    text = (DIAGRAMS / page).read_text(encoding="utf-8")
    found = re.finditer(r"```mermaid\n(.*?)```", text, flags=re.DOTALL)
    return [str(match.group(1)) for match in found]


def _steps(block: str) -> tuple[str, ...]:
    found = re.finditer(r'^ {4}([a-z_]+)\["\1<br>', block, flags=re.MULTILINE)
    return tuple(str(match.group(1)) for match in found)


def test_the_module_map_names_every_module_and_only_those() -> None:
    (block,) = _blocks("module-map.md")
    drawn = re.findall(r"^ {8}([a-z_]+)$", block, flags=re.MULTILINE)
    assert sorted(drawn) == sorted(module.name for module in MODULES)


def test_the_follower_pass_diagram_names_the_steps_in_their_order() -> None:
    assert _steps(_blocks("factory-loop.md")[0]) == FOLLOWER_STEPS


def test_the_delivery_pass_diagram_names_the_steps_in_their_order() -> None:
    assert _steps(_blocks("delivery-pass.md")[0]) == DELIVERY_STEPS


def test_the_module_layers_diagram_names_the_contract_layers_in_their_order() -> None:
    contracts = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["tool"][
        "importlinter"
    ]["contracts"]
    (contract,) = [c for c in contracts if c["name"] == "module-layers"]
    layers = [layer.replace("(", "").replace(")", "") for layer in contract["layers"]]
    (block,) = _blocks("module-layers.md")
    assert re.findall(r'\["([^<"]+)<br>', block) == layers


def test_no_sequence_diagram_line_holds_a_semicolon() -> None:
    # Mermaid ends a sequence diagram statement at a semicolon, so one inside a message
    # makes the rest of the line a second statement that fails to parse.
    broken = [
        f"{page.name}: {line.strip()}"
        for page in sorted(DIAGRAMS.glob("*.md"))
        for block in _blocks(page.name)
        if block.lstrip().startswith("sequenceDiagram")
        for line in block.splitlines()
        if ";" in line
    ]
    assert not broken
