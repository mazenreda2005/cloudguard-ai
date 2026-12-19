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
      140, 20, 1540, 1260)
group("Region eu-north-1 (Europe, Stockholm)",
      "grIcon=mxgraph.aws4.group_region;strokeColor=#00A4A6;fillColor=none;fontColor=#147EBA;dashed=1;",
      170, 60, 1490, 1020)
group("VPC cloudguard &nbsp;10.40.0.0/24",
      "grIcon=mxgraph.aws4.group_vpc2;strokeColor=#8C4FFF;fillColor=none;fontColor=#8C4FFF;", 330, 110, 830, 930)
AZ = ("fillColor=none;strokeColor=#147EBA;dashed=1;verticalAlign=top;align=left;spacingLeft=10;fontStyle=1;"
      "fontColor=#147EBA;whiteSpace=wrap;html=1;fontSize=13;")
node("Availability Zone eu-north-1a", AZ, 350, 150, 385, 870)
node("Availability Zone eu-north-1b", AZ, 755, 150, 385, 870)
PUBLIC = "grIcon=mxgraph.aws4.group_security_group;grStroke=0;strokeColor=#7AA116;fillColor=#F2F6E8;fontColor=#248814;"
PRIVATE = "grIcon=mxgraph.aws4.group_security_group;grStroke=0;strokeColor=#147EBA;fillColor=#E6F2F8;fontColor=#147EBA;"
group("Public subnet 10.40.0.0/26" + BR + "<span style=\"font-weight:normal\">0.0.0.0/0 to the internet gateway</span>",
      PUBLIC, 365, 190, 355, 120)
node("No public subnet in this zone: one NAT gateway keeps the cost down", TEXT + "fontColor=#545B64;fontSize=11;",
     775, 195, 340, 35)
for x, cidr in ((365, "10.40.0.128/26"), (770, "10.40.0.192/26")):
    group(f"Private subnet {cidr}" + BR + "<span style=\"font-weight:normal\">0.0.0.0/0 to the NAT gateway; "
          "S3 through the gateway endpoint</span>", PRIVATE, x, 330, 355, 675)

# --- public subnet and VPC edge -------------------------------------------------------------
nat = shape("<b>NAT gateway</b> + Elastic IP" + BR + "outbound only", "nat_gateway", "#8C4FFF", 600, 226, 48)
igw = shape("Internet<br>gateway", "internet_gateway", "#8C4FFF", 1136, 226, 48)
edge(nat, igw, "outbound HTTPS")
endpoint = shape("S3 gateway<br>endpoint", "endpoints", "#8C4FFF", 1136, 116, 48)

# --- load balancer and Auto Scaling group across both private subnets ----------------------
lb = node("", "fillColor=#FFFFFF;strokeColor=#8C4FFF;rounded=1;arcSize=6;html=1;", 380, 400, 730, 70)
shape("", "application_load_balancer", "#8C4FFF", 392, 411, 48)
node("<b>Application Load Balancer</b> cloudguard, internal, in both private subnets" + BR
     + "listener HTTP 80 to target group port 5173; health check /api/v1/health",
     TEXT, 450, 410, 650, 50)
asg = group("Auto Scaling group cloudguard" + BR
            + "<span style=\"font-weight:normal\">min 1, max 3; target tracking keeps CPU at 60%</span>",
            "grIcon=mxgraph.aws4.group_auto_scaling_group;strokeColor=#ED7100;fillColor=none;fontColor=#D05C17;"
            "dashed=1;", 380, 490, 730, 300)
INSTANCE = "grIcon=mxgraph.aws4.group_ec2_instance_contents;strokeColor=#ED7100;fillColor=#FFFFFF;fontColor=#D05C17;"
first = group("EC2 t3.medium, Amazon Linux 2023, IMDSv2" + BR
              + "<span style=\"font-weight:normal\">launch template; user data app-setup.sh</span>",
              INSTANCE, 395, 560, 330, 165)
node("<b>web</b> nginx + React &nbsp;<b>api</b> FastAPI" + BR + "<b>ai-worker</b> explanations, fixes, evaluations"
     + BR + "<b>scan-worker</b> Checkov, KICS, Trivy; no network out" + BR + "<b>db</b> TCP proxy to RDS",
     BOX, 405, 615, 310, 95)
second = group("EC2 t3.medium, added under load" + BR
               + "<span style=\"font-weight:normal\">same launch template and containers</span>",
               INSTANCE + "dashed=1;", 785, 560, 330, 165)
node("Scale out: average CPU above 60%." + BR + "Scale in: when it falls again." + BR
     + "No key pair; Session Manager only.", TEXT + "fontColor=#545B64;", 800, 620, 300, 70)
shape("<b>EBS</b> gp3 30 GB per instance, encrypted", "volume", "#7AA116", 400, 738, 36, RIGHT)
edge(lb, first, "", ((700, 520),), "exitX=0.44;exitY=1;entryX=0.92;entryY=0;")
edge(lb, second, "", ((1080, 520),), "exitX=0.96;exitY=1;entryX=0.9;entryY=0;")

# --- database -------------------------------------------------------------------------------
rds = service("", "rds", "#C925D1", 400, 870)
node("<b>Amazon RDS</b> PostgreSQL 17 + pgvector" + BR + "db.t4g.micro, gp3 20 GB, encrypted" + BR
     + "shared by every instance; queue and data", TEXT, 470, 860, 255, 70)
node("DB subnet group spans both zones. The Multi-AZ standby is off to save cost (db_multi_az).",
     TEXT + "fontColor=#545B64;fontSize=11;", 785, 870, 330, 45)
edge(first, rds, "5432", ((700, 840), (430, 840)), "exitX=0.92;exitY=1;")
edge(second, rds, "", ((950, 840), (430, 840)), "exitX=0.5;exitY=1;")

# --- regional services ----------------------------------------------------------------------
s3 = service("", "s3", "#7AA116", 1215, 110)
node("<b>Amazon S3</b> cloudguard-artifacts-&lt;account&gt;-eu-north-1" + BR
     + "Block Public Access, versioning, SSE-S3, TLS only" + BR
     + "<b>raw/</b> uploads, benchmark &nbsp;<b>processed/</b> fixed files" + BR
     + "<b>results/</b> reports, metrics &nbsp;<b>release/</b> app archive", TEXT, 1285, 100, 370, 80)
cw = service("", "cloudwatch_2", "#E7157B", 1215, 250)
node("<b>Amazon CloudWatch</b>" + BR + "Logs /cloudguard/app from every container" + BR
     + "5 metric filters; dashboard CloudGuard" + BR
     + "alarms: errors, CPU, load balancer, idle-stop", TEXT, 1285, 240, 370, 80)
events = service("", "eventbridge", "#E7157B", 1215, 400)
node("<b>EventBridge</b>" + BR + "rate(15 minutes)", TEXT + "align=center;", 1180, 462, 130, 40)
lam = service("", "lambda", "#ED7100", 1450, 400)
node("<b>Lambda</b> idle-stop" + BR + "scales to 0 and stops" + BR + "RDS after 60 idle min", TEXT, 1518, 395, 140, 65)
secrets = service("", "secrets_manager", "#DD344C", 1215, 560)
node("<b>Secrets Manager</b> RDS password, managed by RDS" + BR
     + "<b>Parameter Store</b> /cloudguard/: model settings," + BR + "admin password", TEXT, 1285, 555, 370, 60)
bedrock = service("", "bedrock", "#01A88D", 1215, 700, 60, "opacity=55;")
node("<b>Amazon Bedrock</b>" + BR + "Claude, EU inference profile;" + BR + "quota still 0, so the app runs" + BR
     + "in labelled mock mode", TEXT + "fontColor=#545B64;", 1285, 690, 250, 75)
ssm = service("", "systems_manager", "#E7157B", 215, 405)
node("<b>Systems Manager</b>" + BR + "Session Manager" + BR + "port forwarding", TEXT + "align=center;",
     175, 470, 140, 60)
user = shape("<b>Team members</b>" + BR + "browser + AWS CLI", "user", "#232F3D", 50, 412, 50, "strokeColor=none;")

# --- data flows -----------------------------------------------------------------------------
edge(user, ssm, "1")
edge(ssm, lb, "1")
edge(endpoint, s3, "2")
edge(igw, cw, "3", ((1195, 250), (1195, 280)))
edge(igw, secrets, "6", ((1195, 250), (1195, 590)))
edge(igw, bedrock, "5", ((1195, 250), (1195, 730)), "dashed=1;")
edge(events, lam, "invokes")
edge(lam, cw, "reads metrics", ((1480, 375), (1245, 375)))
edge(lam, asg, "4 scale to 0", ((1480, 520), (1170, 520), (1170, 770)), "exitX=0.5;exitY=1;entryX=1;entryY=0.93;")

# --- IAM (global), security groups and legend -----------------------------------------------
iam = service("", "identity_and_access_management", "#DD344C", 190, 1105)
node("<b>AWS IAM</b> (global)" + BR + "Role <b>cloudguard-app</b> through the instance profile: S3 raw/ processed/ "
     "results/, its log group, the RDS secret, /cloudguard/ parameters, Bedrock EU profiles" + BR
     + "Role <b>cloudguard-idle-stop</b> for Lambda: scale only this group, stop only this database" + BR
     + "Group <b>cloudguard-team</b>: one IAM user per member; tunnels and read-only views. No access keys in code",
     TEXT, 260, 1095, 900, 75)
node("<b>Security groups</b> (nothing is open to the internet, no SSH)" + BR
     + "cloudguard-alb: port 80 from the instances only" + BR
     + "cloudguard-app: 5173 from the load balancer only; out 443, 5432 to RDS, 80 to the load balancer" + BR
     + "cloudguard-db: 5432 from the instances only", TEXT, 260, 1180, 900, 75)
node("<b>Data flows</b>" + BR + "1 &nbsp;Dashboard: Session Manager tunnel to the internal load balancer" + BR
     + "2 &nbsp;Uploads, fixed files, reports, benchmark in S3" + BR
     + "3 &nbsp;Logs and metrics to CloudWatch" + BR + "4 &nbsp;Idle check scales to 0 and stops RDS" + BR
     + "5 &nbsp;Model calls once Bedrock quota is granted" + BR
     + "6 &nbsp;Secrets read at boot" + BR
     + "Terraform in infra/terraform", TEXT, 1200, 1095, 460, 145)

xml = (
    '<mxfile host="app.diagrams.net"><diagram id="cloudguard" name="CloudGuard AWS">'
    '<mxGraphModel dx="1700" dy="1300" grid="1" gridSize="10" guides="1" tooltips="1" connect="1" arrows="1" '
    'fold="1" page="1" pageScale="1" pageWidth="1700" pageHeight="1300" math="0" shadow="0"><root>'
    '<mxCell id="0"/><mxCell id="1" parent="0"/>' + "".join(cells) + "</root></mxGraphModel></diagram></mxfile>"
)
out = Path(__file__).with_name("cloudguard-aws.drawio")
out.write_text(xml, encoding="utf-8", newline="\n")
print(out)
