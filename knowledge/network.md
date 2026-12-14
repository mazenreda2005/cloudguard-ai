# Network

## Security group ingress
source: https://docs.aws.amazon.com/vpc/latest/userguide/vpc-security-groups.html
controls: network.open_ingress

Inbound rules should allow only the sources and ports that are needed. 0.0.0.0/0 covers every IPv4 address and ::/0 every IPv6 address; two halves such as 0.0.0.0/1 and 128.0.0.0/1 are equivalent to the whole internet. Public access is normal only for web ports 80 and 443 in front of a public service. SSH, RDP, databases and admin tools should be limited to a private range or another security group. For shell access prefer AWS Systems Manager Session Manager, which needs no inbound port. Narrowing a rule cuts off anyone outside the new range, so the right range must come from the owner.

## Security group egress
source: https://docs.aws.amazon.com/vpc/latest/userguide/security-group-rules.html
controls: network.open_egress

Open outbound rules are the AWS default and are often accepted. Restricting them limits data exfiltration and command-and-control traffic. Many workloads need HTTPS to AWS APIs and package sources, so tighten outbound rules with knowledge of dependencies.

## RDS public access
source: https://docs.aws.amazon.com/AmazonRDS/latest/UserGuide/USER_VPC.WorkingWithRDSInstanceinaVPC.html
controls: rds.public_access

publicly_accessible = true gives the instance a public DNS name that resolves to a public IP. The default in Terraform is false. Keep databases in private subnets and reach them from the application security group, or through a bastion or VPN for administration. Turning it off interrupts clients that connect from outside the VPC.

## EKS API endpoint
source: https://docs.aws.amazon.com/eks/latest/userguide/cluster-endpoint.html
controls: eks.public_endpoint

By default the Kubernetes API server endpoint is public and open to 0.0.0.0/0, although requests still need authentication. Set endpoint_private_access = true and endpoint_public_access = false, or keep the public endpoint and limit public_access_cidrs. Disabling public access requires that administrators and CI can reach the VPC.

## Load balancer listeners
source: https://docs.aws.amazon.com/elasticloadbalancing/latest/application/create-https-listener.html
controls: elb.https

An HTTP listener that forwards to targets sends traffic in clear text. Use an HTTPS listener with an ACM certificate and a current TLS policy. A listener on port 80 whose only action is a redirect to HTTPS is correct and is not a finding. Moving to HTTPS needs a certificate ARN, which usually is not in the code.
