"""Generate the Logic App (Consumption) workflow that relays requests to Microsoft 365 connectors.

MCP servers (Work IQ, plus Power Platform admin):
  Request body: {"server": "mail|me|calendar|teams|copilot|onedrive|sharepoint|word|ppadmin", "path": "/servers/...", "rpc": {...}}
  The JSON-RPC body is relayed to the named connector.
REST connectors (Planner, To Do, Viva Engage, OneNote, Office 365 Users), read-only:
  Request body: {"server": "planner|todo|engage|onenote|users", "path": "/v1.0/me/planner/tasks", "queries": {...}}
  Always sent as GET, so the proxy can't change tasks.
Response: {"status", "code", "headers", "body"}  (body = connector response)

Run history inputs/outputs are secured so no mailbox content is retained in Azure.

  python build_definition.py --subscription <id> --resource-group <rg>   # workflow JSON for code view
  python build_definition.py --arm > azuredeploy.json                     # ARM template: connections + Logic App
"""

import argparse
import json

SERVERS = {
    "mail": "a365outlookmailmcp",
    "me": "a365memcp",
    "calendar": "a365outlookcalendarmcp",
    "teams": "a365teamsmcp",
    "copilot": "a365copilotchatmcp",
    "onedrive": "workiqonedrive",
    "sharepoint": "workiqsharepoint",
    "word": "a365wordmcp",
    "ppadmin": "powerplatformadminv2",
}
# server key -> (connection name, managed API name)
REST_SERVERS = {
    "planner": ("planner", "planner"),
    "todo": ("todo", "todo"),
    "engage": ("yammer", "yammer"),
    "onenote": ("onenote", "onenote"),
    "users": ("office365users", "office365users"),
}


def _case(key: str, conn: str, inputs: dict, sec) -> dict:
    act = f"{key}_call"
    return {
        "case": key,
        "actions": {
            act: {
                "type": "ApiConnection",
                "runtimeConfiguration": sec(["inputs", "outputs"]),
                "inputs": {"host": {"connection": {"name": f"@parameters('$connections')['{conn}']['connectionId']"}}, **inputs},
            },
            f"Respond_{key}": {
                "type": "Response",
                "kind": "Http",
                "runAfter": {act: ["Succeeded", "Failed"]},
                "runtimeConfiguration": sec(["inputs"]),
                "inputs": {
                    "statusCode": 200,
                    "body": {
                        "status": f"@{{actions('{act}')?['status']}}",
                        "code": f"@{{outputs('{act}')?['statusCode']}}",
                        "headers": f"@outputs('{act}')?['headers']",
                        "body": f"@body('{act}')",
                    },
                },
            },
        },
    }


def _sec(p):
    return {"secureData": {"properties": p}}


def _connections() -> dict[str, str]:
    """connection name -> managed API name"""
    return {c: c for c in SERVERS.values()} | {conn: api for conn, api in REST_SERVERS.values()}


def definition() -> dict:
    sec = _sec
    cases = {}
    for key, conn in SERVERS.items():
        cases[key] = _case(key, conn, {"method": "post", "path": "@{triggerBody()?['path']}", "body": "@triggerBody()?['rpc']"}, sec)
    for key, (conn, _api) in REST_SERVERS.items():
        cases[key] = _case(key, conn, {"method": "get", "path": "@{triggerBody()?['path']}",
                                       "queries": "@triggerBody()?['queries']"}, sec)
    return {
            "$schema": "https://schema.management.azure.com/providers/Microsoft.Logic/schemas/2016-06-01/workflowdefinition.json#",
            "contentVersion": "1.0.0.0",
            "triggers": {
                "When_an_HTTP_request_is_received": {
                    "type": "Request",
                    "kind": "Http",
                    "inputs": {"method": "POST"},
                    "runtimeConfiguration": sec(["inputs", "outputs"]),
                }
            },
            "actions": {
                "Switch_server": {
                    "type": "Switch",
                    "expression": "@{triggerBody()?['server']}",
                    "runAfter": {},
                    "cases": cases,
                    "default": {
                        "actions": {
                            "Respond_unknown": {
                                "type": "Response",
                                "kind": "Http",
                                "inputs": {"statusCode": 400, "body": "unknown server"},
                            }
                        }
                    },
                }
            },
            "outputs": {},
            "parameters": {"$connections": {"type": "Object", "defaultValue": {}}},
    }


def build(sub: str, rg: str, loc: str) -> dict:
    connections = _connections()
    return {
        "definition": definition(),
        "parameters": {
            "$connections": {
                "type": "Object",
                "value": {
                    c: {
                        "id": f"/subscriptions/{sub}/providers/Microsoft.Web/locations/{loc}/managedApis/{api}",
                        "connectionId": f"/subscriptions/{sub}/resourceGroups/{rg}/providers/Microsoft.Web/connections/{c}",
                        "connectionName": c,
                        "connectionProperties": {},
                    }
                    for c, api in connections.items()
                },
            }
        },
    }


CONNECTION_LABELS = {
    "a365outlookmailmcp": "Work IQ Mail (MCP)",
    "a365memcp": "Work IQ User (MCP)",
    "a365outlookcalendarmcp": "Work IQ Calendar (MCP)",
    "a365teamsmcp": "Work IQ Teams (MCP)",
    "a365copilotchatmcp": "Work IQ Copilot (MCP)",
    "workiqonedrive": "Work IQ OneDrive (MCP)",
    "workiqsharepoint": "Work IQ SharePoint (MCP)",
    "planner": "Planner (read-only use)",
    "todo": "Microsoft To Do (read-only use)",
    "powerplatformadminv2": "Power Platform for Admins V2 (MCP)",
    "yammer": "Viva Engage (read-only use)",
    "a365wordmcp": "Work IQ Word (MCP)",
    "onenote": "OneNote (Business) (read-only use)",
    "office365users": "Office 365 Users (read-only use)",
}


def arm() -> dict:
    """ARM template: one API connection per connector (unauthorised until you sign in) and the Logic App."""
    conns = _connections()
    conn_resources = [
        {
            "type": "Microsoft.Web/connections",
            "apiVersion": "2016-06-01",
            "name": name,
            "location": "[parameters('location')]",
            "properties": {
                "displayName": f"[concat('{CONNECTION_LABELS.get(name, name)} - ', parameters('workflowName'))]",
                "api": {"id": f"[subscriptionResourceId('Microsoft.Web/locations/managedApis', parameters('location'), '{api}')]"},
            },
        }
        for name, api in conns.items()
    ]
    workflow = {
        "type": "Microsoft.Logic/workflows",
        "apiVersion": "2019-05-01",
        "name": "[parameters('workflowName')]",
        "location": "[parameters('location')]",
        "dependsOn": [f"[resourceId('Microsoft.Web/connections', '{n}')]" for n in conns],
        "properties": {
            "state": "Enabled",
            "definition": definition(),
            "parameters": {
                "$connections": {
                    "value": {
                        n: {
                            "id": f"[subscriptionResourceId('Microsoft.Web/locations/managedApis', parameters('location'), '{api}')]",
                            "connectionId": f"[resourceId('Microsoft.Web/connections', '{n}')]",
                            "connectionName": n,
                        }
                        for n, api in conns.items()
                    }
                }
            },
        },
    }
    return {
        "$schema": "https://schema.management.azure.com/schemas/2019-04-01/deploymentTemplate.json#",
        "contentVersion": "1.0.0.0",
        "metadata": {"description": "WorkStation proxy: a Consumption Logic App relaying read requests to Work IQ MCP, Planner and To Do connectors. Generated by infra/logicapp/build_definition.py --arm."},
        "parameters": {
            "workflowName": {"type": "string", "defaultValue": "WorkStation-proxy", "metadata": {"description": "Name of the Logic App."}},
            "location": {"type": "string", "defaultValue": "[resourceGroup().location]", "metadata": {"description": "Region. Work IQ connectors must be available there."}},
        },
        "resources": conn_resources + [workflow],
        "outputs": {
            "workflowId": {"type": "string", "value": "[resourceId('Microsoft.Logic/workflows', parameters('workflowName'))]"},
            "connections": {"type": "array", "value": list(conns)},
        },
    }


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--arm", action="store_true", help="print an ARM template (connections + Logic App) instead")
    ap.add_argument("--subscription")
    ap.add_argument("--resource-group")
    ap.add_argument("--location", default="australiaeast")
    a = ap.parse_args()
    if a.arm:
        print(json.dumps(arm(), indent=2))
    else:
        if not (a.subscription and a.resource_group):
            ap.error("--subscription and --resource-group are required without --arm")
        print(json.dumps(build(a.subscription, a.resource_group, a.location), indent=2))
