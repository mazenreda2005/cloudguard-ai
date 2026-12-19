"""Writes cloudguard-aws.drawio: the AWS architecture as deployed by infra/terraform.

Run: python docs/architecture/make_diagram.py   then open the file in draw.io (app.diagrams.net).
Edit the numbers here, not the drawing, so the two stay the same.
"""

from pathlib import Path
from xml.sax.saxutils import escape

cells: list[str] = []
_next = iter(range(2, 10_000))

GROUP = (
    "points=[];outlineConnect=0;gradientColor=none;html=1;whiteSpace=wrap;fontSize=13;fontStyle=1;container=0;"
    "pointerEvents=0;collapsible=0;recursiveResize=0;shape=mxgraph.aws4.group;verticalAlign=top;align=left;"
    "spacingLeft=30;"
)
ICON = (
    "sketch=0;outlineConnect=0;fontColor=#232F3E;strokeColor=#ffffff;dashed=0;verticalLabelPosition=bottom;"
    "verticalAlign=top;align=center;html=1;fontSize=12;fontStyle=0;aspect=fixed;"
)
TEXT = "text;html=1;whiteSpace=wrap;align=left;verticalAlign=top;fontSize=12;fontColor=#232F3E;spacing=2;"
BOX = "rounded=1;arcSize=8;html=1;whiteSpace=wrap;fontSize=12;fillColor=#FFFFFF;strokeColor=#ED7100;fontColor=#232F3E;"
EDGE = (
    "edgeStyle=orthogonalEdgeStyle;rounded=0;html=1;endArrow=block;endFill=1;strokeColor=#545B64;strokeWidth=2;"
    "fontSize=13;fontStyle=1;fontColor=#232F3E;labelBackgroundColor=#FFFFFF;"
)



def node(value: str, style: str, x: float, y: float, w: float, h: float) -> str:
    cid = f"n{next(_next)}"
    cells.append(
        f'<mxCell id="{cid}" value="{escape(value, {chr(34): "&quot;"})}" style="{style}" vertex="1" parent="1">'
        f'<mxGeometry x="{x}" y="{y}" width="{w}" height="{h}" as="geometry"/></mxCell>'
    )
    return cid


def group(label: str, style: str, x: float, y: float, w: float, h: float) -> str:
    return node(label, GROUP + style, x, y, w, h)


def service(label: str, icon: str, color: str, x: float, y: float, size: float = 60, extra: str = "") -> str:
    style = ICON + f"fillColor={color};shape=mxgraph.aws4.resourceIcon;resIcon=mxgraph.aws4.{icon};" + extra
    return node(label, style, x, y, size, size)


def shape(label: str, name: str, color: str, x: float, y: float, size: float = 48, extra: str = "") -> str:
    style = ICON + f"fillColor={color};strokeColor=none;pointerEvents=1;shape=mxgraph.aws4.{name};" + extra
    return node(label, style, x, y, size, size)


def edge(source: str, target: str, label: str = "", points: tuple[tuple[float, float], ...] = (), extra: str = "") -> None:
    cid = f"e{next(_next)}"
    waypoints = "".join(f'<mxPoint x="{x}" y="{y}"/>' for x, y in points)
    geometry = f'<Array as="points">{waypoints}</Array>' if points else ""
    cells.append(
        f'<mxCell id="{cid}" value="{escape(label)}" style="{EDGE}{extra}" edge="1" parent="1" source="{source}" '
        f'target="{target}"><mxGeometry relative="1" as="geometry">{geometry}</mxGeometry></mxCell>'
    )


BR = "<br>"
RIGHT = "labelPosition=right;verticalLabelPosition=middle;align=left;verticalAlign=middle;spacingLeft=6;"

# --- containers (drawn first, so they sit behind) -------------------------------------------
group("AWS Cloud", "grIcon=mxgraph.aws4.group_aws_cloud_alt;strokeColor=#232F3E;fillColor=none;fontColor=#232F3E;",
      140, 20, 1540, 1080)
group("Region eu-north-1 (Europe, Stockholm)",
      "grIcon=mxgraph.aws4.group_region;strokeColor=#00A4A6;fillColor=none;fontColor=#147EBA;dashed=1;",
      170, 60, 1490, 880)
group("VPC cloudguard &nbsp;10.40.0.0/24",
      "grIcon=mxgraph.aws4.group_vpc2;strokeColor=#8C4FFF;fillColor=none;fontColor=#8C4FFF;", 350, 105, 750, 760)
node("Availability Zone eu-north-1a",
     "fillColor=none;strokeColor=#147EBA;dashed=1;verticalAlign=top;align=left;spacingLeft=10;fontStyle=1;"
     "fontColor=#147EBA;whiteSpace=wrap;html=1;fontSize=13;", 375, 150, 700, 690)
group("Public subnet 10.40.0.0/26 &nbsp;(route table: 0.0.0.0/0 to the internet gateway)",
      "grIcon=mxgraph.aws4.group_security_group;grStroke=0;strokeColor=#7AA116;fillColor=#F2F6E8;fontColor=#248814;",
      395, 190, 660, 630)
node("Security group cloudguard-app: no inbound rules, outbound TCP 443 only",
     "fillColor=none;strokeColor=#DD3522;verticalAlign=top;align=left;spacingLeft=10;fontStyle=1;fontColor=#DD3522;"
     "whiteSpace=wrap;html=1;fontSize=12;", 415, 235, 620, 565)
ec2 = group("EC2 instance t3.medium (2 vCPU, 4 GiB), Amazon Linux 2023, IMDSv2" + BR
            + "<span style=\"font-weight:normal\">user data: instance-setup.sh installs Docker Compose; "
            "no key pair, reached through Session Manager</span>",
            "grIcon=mxgraph.aws4.group_ec2_instance_contents;strokeColor=#ED7100;fillColor=#FFFFFF;fontColor=#D05C17;",
            440, 280, 575, 380)

# --- the containers on the instance ---------------------------------------------------------
web = node("<b>web</b>: nginx + React dashboard (port 5173)", BOX, 465, 350, 255, 50)
api = node("<b>api</b>: FastAPI, sign-in, fix approvals, audit log", BOX, 740, 350, 255, 50)
scan = node("<b>scan-worker</b>: Checkov, KICS, Trivy" + BR + "internal network only, no AWS credentials",
            BOX, 465, 430, 255, 60)
ai = node("<b>ai-worker</b>: AI explanations, fixes," + BR + "evaluation runs on the benchmark", BOX, 740, 430, 255, 60)
db = node("<b>db</b>: PostgreSQL 17 + pgvector" + BR + "(internal network only)", BOX, 600, 525, 255, 50)
node("Docker Compose: non-root, read-only containers; jobs pass through a PostgreSQL queue",
     TEXT + "fontColor=#545B64;fontSize=11;align=center;", 465, 600, 530, 30)
edge(web, api)
edge(api, db, "", ((1005, 375), (1005, 512), (867, 512)), "exitX=1;exitY=0.5;")
edge(scan, db, "", ((592, 550),))
edge(ai, db, "", ((867, 512),))
ebs = shape("<b>EBS</b> gp3 30 GB root volume, encrypted" + BR + "(Docker images, database files)",
            "volume", "#7AA116", 455, 700, 48, RIGHT)
edge(ec2, ebs, "", (), "endArrow=none;dashed=1;strokeWidth=1;")

igw = shape("Internet<br>gateway", "internet_gateway", "#8C4FFF", 1076, 455, 48)
edge(ec2, igw, "", ((1040, 479),))
node("<b>HTTPS<br>443 out</b>", TEXT + "align=center;fontSize=11;", 1017, 440, 58, 34)

# --- regional services ----------------------------------------------------------------------
s3 = service("", "s3", "#7AA116", 1180, 105)
node("<b>Amazon S3</b> cloudguard-artifacts-&lt;account&gt;-eu-north-1" + BR
     + "Block Public Access on, versioning, SSE-S3, TLS-only policy" + BR
     + "<b>raw/</b> uploads as received, benchmark (24 cases)" + BR
     + "<b>processed/</b> files after approved fixes" + BR
     + "<b>results/</b> reports, evaluation metrics" + BR
     + "<b>release/</b> application archive for the instance", TEXT, 1250, 90, 400, 125)
cw = service("", "cloudwatch_2", "#E7157B", 1180, 270)
node("<b>Amazon CloudWatch</b>" + BR + "Logs /cloudguard/app (30 days) from every container" + BR
     + "5 metric filters: requests, latency, jobs, failures, errors" + BR
     + "Dashboard CloudGuard, 4 alarms (errors, CPU," + BR
     + "idle-stop errors, auto-recover on host failure)", TEXT, 1250, 255, 400, 110)
bedrock = service("", "bedrock", "#01A88D", 1180, 415, 60, "opacity=55;")
node("<b>Amazon Bedrock</b>" + BR + "Claude, EU inference profile" + BR
     + "IAM permission in place;" + BR + "quota still 0, so the app" + BR + "runs in labelled mock mode",
     TEXT + "fontColor=#545B64;", 1250, 405, 185, 85)
events = service("", "eventbridge", "#E7157B", 1180, 580)
node("<b>EventBridge</b> rule" + BR + "rate(15 minutes)", TEXT + "align=center;", 1145, 645, 130, 40)
lam = service("", "lambda", "#ED7100", 1420, 580)
node("<b>Lambda</b> cloudguard-idle-stop" + BR + "stops the instance after" + BR + "60 idle minutes",
     TEXT, 1490, 575, 165, 70)
ssm = service("", "systems_manager", "#E7157B", 230, 430)
node("<b>Systems Manager</b>" + BR + "Session Manager" + BR + "port forwarding", TEXT + "align=center;",
     190, 495, 140, 60)
user = shape("<b>Team members</b>" + BR + "browser + AWS CLI", "user", "#232F3D", 50, 437, 50, "strokeColor=none;")

# --- data flows -----------------------------------------------------------------------------
edge(user, ssm, "1")
edge(ssm, web, "1", ((360, 460), (360, 375)))
edge(igw, s3, "2", ((1140, 479), (1140, 135)))
edge(igw, cw, "3", ((1140, 479), (1140, 300)))
edge(igw, bedrock, "5", ((1140, 479), (1140, 445)), "dashed=1;")
edge(events, lam, "invokes")
edge(lam, cw, "reads metrics", ((1450, 392), (1210, 392)))
edge(lam, ec2, "4 StopInstances", ((1450, 900), (727, 900)))

# --- IAM (global) and legend ----------------------------------------------------------------
iam = service("", "identity_and_access_management", "#DD344C", 190, 965)
node("<b>AWS IAM</b> (global)" + BR + "Role <b>cloudguard-app</b> via the EC2 instance profile: Bedrock EU profiles, "
     "S3 raw/ processed/ results/, its own log group" + BR
     + "Role <b>cloudguard-idle-stop</b> for Lambda: stop only this instance, read metrics" + BR
     + "No access keys in code; one IAM user per team member", TEXT, 260, 955, 640, 80)
node("<b>Data flows</b>" + BR + "1 &nbsp;Dashboard: browser to Session Manager to the web container" + BR
     + "2 &nbsp;Uploads, fixed files, reports and the benchmark in S3" + BR
     + "3 &nbsp;Container logs to CloudWatch Logs" + BR + "4 &nbsp;Idle check stops the instance" + BR
     + "5 &nbsp;Model calls once Bedrock quota is granted (dashed)" + BR
     + "All infrastructure: Terraform in infra/terraform", TEXT, 1180, 955, 470, 125)

xml = (
    '<mxfile host="app.diagrams.net"><diagram id="cloudguard" name="CloudGuard AWS">'
    '<mxGraphModel dx="1700" dy="1120" grid="1" gridSize="10" guides="1" tooltips="1" connect="1" arrows="1" '
    'fold="1" page="1" pageScale="1" pageWidth="1700" pageHeight="1120" math="0" shadow="0"><root>'
    '<mxCell id="0"/><mxCell id="1" parent="0"/>' + "".join(cells) + "</root></mxGraphModel></diagram></mxfile>"
)
out = Path(__file__).with_name("cloudguard-aws.drawio")
out.write_text(xml, encoding="utf-8", newline="\n")
print(out)
