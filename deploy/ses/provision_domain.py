#!/usr/bin/env python3
"""Provision an Amazon SES sending domain the usual way:

1. Create/verify the SES domain identity (Easy DKIM)
2. Set custom MAIL FROM to bounce.<domain>
3. Publish SES DKIM + MAIL FROM records in Cloudflare
4. Wait until SES reports the identity as verified

Stalwart keeps owning normal mail DNS (MX/SPF/DKIM/DMARC) via its Cloudflare
provider. This script only writes SES-specific records.

Required env:
  AWS_ACCESS_KEY_ID / AWS_SECRET_ACCESS_KEY  (or a normal AWS profile)
  AWS_REGION           default: ap-south-1
  CF_API_TOKEN         Cloudflare token with Zone:Read + DNS:Edit

Optional:
  MAIL_FROM_SUBDOMAIN  default: bounce
"""

from __future__ import annotations

import argparse
import os
import sys
import time
from typing import Any

try:
    import boto3
    from botocore.exceptions import ClientError
except ImportError:
    sys.exit("Install deps first: pip install -r deploy/ses/requirements.txt")

try:
    import requests
except ImportError:
    sys.exit("Install deps first: pip install -r deploy/ses/requirements.txt")


CF_API = "https://api.cloudflare.com/client/v4"


def env(name: str, default: str | None = None) -> str:
    value = os.environ.get(name, default)
    if not value:
        sys.exit(f"Missing required environment variable: {name}")
    return value


def ses_client(region: str):
    return boto3.client("sesv2", region_name=region)


def ensure_identity(ses, domain: str) -> dict[str, Any]:
    try:
        return ses.get_email_identity(EmailIdentity=domain)
    except ClientError as exc:
        if exc.response["Error"]["Code"] != "NotFoundException":
            raise
        print(f"==> Creating SES identity {domain}")
        ses.create_email_identity(
            EmailIdentity=domain,
            DkimSigningAttributes={"NextSigningKeyLength": "RSA_2048_BIT"},
        )
        return ses.get_email_identity(EmailIdentity=domain)


def ensure_mail_from(ses, domain: str, mail_from: str) -> None:
    print(f"==> MAIL FROM {mail_from}")
    ses.put_email_identity_mail_from_attributes(
        EmailIdentity=domain,
        MailFromDomain=mail_from,
        BehaviorOnMxFailure="USE_DEFAULT_VALUE",
    )


def cf_headers(token: str) -> dict[str, str]:
    return {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
    }


def cf_zone_id(token: str, domain: str) -> str:
    # Walk parents so mail.example.com still finds example.com.
    labels = domain.split(".")
    candidates = [".".join(labels[i:]) for i in range(0, len(labels) - 1)]
    for name in candidates:
        r = requests.get(
            f"{CF_API}/zones",
            headers=cf_headers(token),
            params={"name": name, "status": "active"},
            timeout=30,
        )
        r.raise_for_status()
        result = r.json().get("result") or []
        if result:
            return result[0]["id"]
    sys.exit(f"Cloudflare zone not found for {domain}")


def cf_upsert(
    token: str,
    zone_id: str,
    *,
    type_: str,
    name: str,
    content: str,
    priority: int | None = None,
) -> None:
    params = {"type": type_, "name": name}
    r = requests.get(
        f"{CF_API}/zones/{zone_id}/dns_records",
        headers=cf_headers(token),
        params=params,
        timeout=30,
    )
    r.raise_for_status()
    existing = r.json().get("result") or []

    body: dict[str, Any] = {
        "type": type_,
        "name": name,
        "content": content,
        "ttl": 300,
        "proxied": False,
    }
    if priority is not None:
        body["priority"] = priority

    if existing:
        rid = existing[0]["id"]
        print(f"    update {type_} {name}")
        ur = requests.put(
            f"{CF_API}/zones/{zone_id}/dns_records/{rid}",
            headers=cf_headers(token),
            json=body,
            timeout=30,
        )
        ur.raise_for_status()
        if not ur.json().get("success", True):
            sys.exit(ur.text)
    else:
        print(f"    create {type_} {name}")
        cr = requests.post(
            f"{CF_API}/zones/{zone_id}/dns_records",
            headers=cf_headers(token),
            json=body,
            timeout=30,
        )
        cr.raise_for_status()
        if not cr.json().get("success", True):
            sys.exit(cr.text)


def publish_dns(
    token: str,
    domain: str,
    identity: dict[str, Any],
    mail_from: str,
    region: str,
) -> None:
    zone_id = cf_zone_id(token, domain)
    dkim = identity.get("DkimAttributes") or {}
    tokens = dkim.get("Tokens") or []
    signing_host = dkim.get("SigningHostedZone") or "dkim.amazonses.com"
    if not tokens:
        sys.exit("SES returned no DKIM tokens yet; retry in a minute")

    print("==> Publishing SES DKIM CNAMEs in Cloudflare")
    for token_value in tokens:
        name = f"{token_value}._domainkey.{domain}"
        content = f"{token_value}.{signing_host}"
        cf_upsert(token, zone_id, type_="CNAME", name=name, content=content)

    print("==> Publishing MAIL FROM MX + SPF")
    mx = f"feedback-smtp.{region}.amazonses.com"
    cf_upsert(token, zone_id, type_="MX", name=mail_from, content=mx, priority=10)
    cf_upsert(
        token,
        zone_id,
        type_="TXT",
        name=mail_from,
        content="v=spf1 include:amazonses.com ~all",
    )


def wait_verified(ses, domain: str, timeout_s: int = 900) -> None:
    print("==> Waiting for SES verification (DNS can take a few minutes)")
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        identity = ses.get_email_identity(EmailIdentity=domain)
        verified = identity.get("VerifiedForSendingStatus")
        dkim = (identity.get("DkimAttributes") or {}).get("Status")
        mail_from = (identity.get("MailFromAttributes") or {}).get("MailFromDomainStatus")
        print(f"    verified={verified} dkim={dkim} mail_from={mail_from}")
        if verified and dkim == "SUCCESS":
            # MAIL FROM can still be PENDING briefly; USE_DEFAULT_VALUE keeps sending safe.
            print("==> SES identity ready for sending")
            return
        time.sleep(20)
    sys.exit("Timed out waiting for SES verification; check Cloudflare records and retry")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("domain", help="Sending domain, e.g. vela.bd")
    parser.add_argument(
        "--no-wait",
        action="store_true",
        help="Publish DNS and exit without waiting for SES verification",
    )
    args = parser.parse_args()

    domain = args.domain.strip(".").lower()
    region = os.environ.get("AWS_REGION") or os.environ.get("AWS_DEFAULT_REGION") or "ap-south-1"
    mail_from_label = os.environ.get("MAIL_FROM_SUBDOMAIN", "bounce")
    mail_from = f"{mail_from_label}.{domain}"
    cf_token = env("CF_API_TOKEN")

    ses = ses_client(region)
    identity = ensure_identity(ses, domain)
    ensure_mail_from(ses, domain, mail_from)
    identity = ses.get_email_identity(EmailIdentity=domain)
    publish_dns(cf_token, domain, identity, mail_from, region)

    if not args.no_wait:
        wait_verified(ses, domain)

    print(
        f"""
Next (one-time SMTP + Stalwart):
  1. SES console → SMTP settings → Create SMTP credentials
  2. On the VPS /etc/stalwart/stalwart.env add:
       SES_SMTP_PASSWORD=<smtp-password>
  3. Put the SMTP username into deploy/stalwart/plan.ndjson (ses route authUsername)
     or: stalwart-cli update MtaRoute --where name=ses --field authUsername=<smtp-username>
  4. deploy/deploy.sh stalwart
  5. sudo systemctl restart stalwart   # pick up SES_SMTP_PASSWORD
  6. Request SES production access if still in sandbox

SMTP host for this region: email-smtp.{region}.amazonaws.com
"""
    )


if __name__ == "__main__":
    main()
