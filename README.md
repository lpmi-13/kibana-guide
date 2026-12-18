# Kibana Guide

Start in the lab launcher: choose an incident and either **Demonstration** or **Guided practice**, then start the run. A new tab opens Kibana when the incident evidence is ready. The built-in coach introduces the problem, walks through the investigation or helps you carry it out, and ends with a summary or practice debrief. You can then try another scenario or replay one with the same scenario key.

[Open the live lab](https://labs.iximiuz.com/playgrounds/kibana-guide-4b932cb4)

Kibana Guide is a hands-on lab for learning how to investigate service incidents in Kibana. It runs a simulated microservice system and an Elastic Stack, then creates repeatable incidents with logs, traces, metrics, dashboards, and alerts. Each run has its own data and Kibana space.

Scenarios cover finding errors in Discover, querying with KQL and ES|QL, exploring dashboards, following traces in APM, and triaging alerts. The goal is to build confidence in finding evidence, narrowing down a problem, and explaining what happened using Kibana's free Basic features.


![Lab launcher with scenario and mode selection](assets/lab-launcher.png)

![Incident briefing while Kibana prepares](assets/incident-briefing.png)

![Coach setting the incident time window in Discover](assets/set-time-window.gif)

![Coach investigating an affected endpoint in Discover](assets/investigate-endpoint.gif)

![Coach inspecting HTTP status codes in Discover](assets/inspect-status-codes.gif)

## Architecture

| Component | Role | Host port |
| --- | --- | --- |
| Lab launcher | Starts scenarios and opens the connected Kibana session | `8090` |
| Learning service | Runs the coach sessions, validation, and feedback | `8091` |
| Scenario controller | Creates isolated runs, incident data, and faults | Internal `8092` |
| Kibana gateway | Serves Kibana with the built-in coach | `5601` |
| Kibana | Provides the investigation UI | Internal `5601` |
| Elasticsearch | Stores incident and learning data | Loopback `9200` |
| Logstash | Ingests service logs | Internal |
| API gateway, auth, catalog, orders, payments | Simulate the services under investigation | Internal |

## Run the lab

### Local development

You need Docker Engine with Compose v2 and roughly 3 GB of available memory. From the repository root:

```sh
cp .env.example .env
./build-all.sh
```

Open <http://localhost:8090> to start a scenario. Use `docker compose down` to stop the stack. For local checks, run:

```sh
python -m unittest discover -s tests -v
python scripts/validate-scenarios.py
python scripts/test-scenario-matrix.py --all
docker compose config -q
```

### iximiuz Labs playground

The [playground manifest](iximiuz/manifest.yaml) runs the same Compose stack with prebuilt images. The launcher opens in the playground pane, and each investigation opens in a new browser tab.

To build and publish a new root filesystem image and update the playground, run:

```sh
bash iximiuz/publish-rootfs-image.sh
```

If the image push succeeds but the playground update fails, retry with `bash iximiuz/publish-rootfs-image.sh --sync-remote`.
