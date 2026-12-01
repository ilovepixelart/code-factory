# Module layers

The inside of one module. Each layer imports only the layers below it, and a layer a module does
not need has no file.

Source: `pyproject.toml` (`[tool.importlinter]`, the `module-layers` contract),
`tests/integration/test_architecture.py`

```mermaid
flowchart TB
    accTitle: Module layers
    accDescr: The seven layers of a module, each importing only the layers below it.

    entry["module<br>the Module description, the only file app.py imports"]
    edges["routes | tools | cli<br>HTTP, MCP and command line edges, kept thin"]
    service["service<br>use cases: the module's public API"]
    io["adapters | repository | ports<br>git, gh and processes; queries; what it reads from other modules"]
    tables["tables<br>SQLAlchemy tables"]
    rules["rules<br>pure domain rules"]
    models["models<br>DTOs and enums"]

    entry --> edges --> service --> io --> tables --> rules --> models
```

## Notes

- Layers on one row (`routes`, `tools`, `cli`) do not import each other.
- Another module is reached only through its `service` and `models`.
- Import-linter enforces the order. A violation is fixed, never baselined.
- A file over 400 lines becomes a package of the same name.
