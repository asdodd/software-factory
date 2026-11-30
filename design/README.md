# Design

The diagrams are PlantUML sources (`*.puml`), with rendered PNGs in `img/`. To re-render after editing a source:

```sh
plantuml -tpng -o img design/*.puml
```

## End-to-end flow ([flow.puml](flow.puml))

![End-to-end flow](img/flow.png)

## Ports and adapters ([components.puml](components.puml))

![Ports and adapters](img/components.png)

## Port interfaces ([ports.puml](ports.puml))

![Port interfaces](img/ports.png)

## Logical ticket states ([workflow-states.puml](workflow-states.puml))

![Logical ticket states](img/workflow-states.png)

## Collaboration loops ([collaboration.puml](collaboration.puml))

![Collaboration loops](img/collaboration.png)

## Documents

| Document | Contents |
|---|---|
| [GO_LIVE.md](GO_LIVE.md) | The config keys and secrets to fill in, and the infrastructure checklist |
| [AGENT_KIT.md](AGENT_KIT.md) | Restricted files (the agent kit: skill, hooks, deny rules), multi-repo tickets, and local workspaces |
