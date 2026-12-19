"""Windows offline CMS trust configuration for independent cleanup review.

Config bytes must match a digest retained outside the Canvas profile. A public
signer's certificate fingerprint does not make its private key available here.
"""
import base64
from hashlib import sha256
import json
import os
import re
import subprocess


def _hex(value):
    return isinstance(value,str) and bool(re.fullmatch(r"[a-f0-9]{64}",value))


def load_trust_config(raw, expected_sha256):
    if (not isinstance(raw,bytes) or len(raw)>32768 or not _hex(expected_sha256)
            or sha256(raw).hexdigest()!=expected_sha256):
        raise ValueError("Use a locally provisioned trust record and its separately retained exact SHA-256.")
    def unique(items):
        out = {}
        for k,v in items:
            if k in out:
                raise ValueError("Repeated trust property.")
            out[k]=v
        return out
    cfg = json.loads(raw,object_pairs_hook=unique)
    if not isinstance(cfg,dict) or set(cfg)!={"schema","lab_scope","signers"} or cfg["schema"]!="canvas.local-cleanup-trust/1":
        raise ValueError("Unsupported cleanup trust configuration.")
    if not isinstance(cfg["lab_scope"],str) or not cfg["lab_scope"].strip() or len(cfg["lab_scope"])>128:
        raise ValueError("A bounded exact lab scope is required.")
    if not isinstance(cfg["signers"],dict) or set(cfg["signers"])!={"cleanup_observer","cleanup_reviewer"}:
        raise ValueError("An individually approved observer and reviewer must be provisioned.")
    for record in cfg["signers"].values():
        if (not isinstance(record,dict) or set(record)!={"principal","certificate_sha256"}
                or not _hex(record["certificate_sha256"])
                or not isinstance(record["principal"],str) or not record["principal"].strip() or len(record["principal"])>128):
            raise ValueError("Incomplete trusted signer.")
    left,right=cfg["signers"].values()
    if (left["principal"].strip().casefold()==right["principal"].strip().casefold()
            or left["certificate_sha256"]==right["certificate_sha256"]):
        raise ValueError("Independent cleanup roles require distinct principals and signing certificates.")
    return cfg


_CMS_SCRIPT = r"""
$ErrorActionPreference='Stop'
Add-Type -AssemblyName System.Security
$payload = [Console]::In.ReadToEnd() | ConvertFrom-Json
$bytes = [Convert]::FromBase64String($payload.content)
$encoded = [Convert]::FromBase64String($payload.signature)
$content = New-Object System.Security.Cryptography.Pkcs.ContentInfo -ArgumentList (,$bytes)
$cms = New-Object System.Security.Cryptography.Pkcs.SignedCms -ArgumentList $content,$true
$cms.Decode($encoded)
if (!$cms.Detached -or $cms.SignerInfos.Count -ne 1) { throw 'Exactly one detached CMS signer is required' }
$signer = $cms.SignerInfos[0]
if ($signer.DigestAlgorithm.Value -notin @('2.16.840.1.101.3.4.2.1','2.16.840.1.101.3.4.2.2','2.16.840.1.101.3.4.2.3')) { throw 'Unsupported digest' }
$cms.CheckSignature($true)
$cert=$signer.Certificate
if (!$cert -or $cert.NotBefore.ToUniversalTime() -gt [DateTime]::UtcNow -or $cert.NotAfter.ToUniversalTime() -lt [DateTime]::UtcNow) { throw 'Signing certificate invalid now' }
$sha=[Security.Cryptography.SHA256]::Create()
try { [BitConverter]::ToString($sha.ComputeHash($cert.RawData)).Replace('-','').ToLowerInvariant() } finally { $sha.Dispose() }
"""


def _windows_cms_certificate(content, signature):
    if os.name!="nt":
        raise PermissionError("Windows certificate verification is not available.")
    system_root=os.environ.get("SystemRoot","")
    if not system_root:
        raise PermissionError("The trusted Windows PowerShell path could not be established.")
    from pathlib import Path
    exe=Path(system_root)/"System32/WindowsPowerShell/v1.0/powershell.exe"
    if not exe.is_absolute() or not exe.is_file():
        raise PermissionError("Windows PowerShell is unavailable.")
    payload=json.dumps({"content":base64.b64encode(content).decode(),"signature":base64.b64encode(signature).decode()})
    try:
        proc=subprocess.run([str(exe),"-NoProfile","-NonInteractive","-Command",_CMS_SCRIPT],
                            input=payload,encoding="ascii",stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=12,check=True)
    except (OSError,ValueError,subprocess.SubprocessError) as exc:
        raise PermissionError("Detached signature could not be authenticated offline.") from exc
    result=proc.stdout.strip()
    if not _hex(result):
        raise PermissionError("No exact signer certificate was established.")
    return result


def make_verifier(config, expected_sha256, *, certificate_reader=_windows_cms_certificate):
    """Constrain successful detached signature checks to configured offline anchors."""
    approved=load_trust_config(config,expected_sha256)
    def verify(content,signature,*,role):
        signer=approved["signers"].get(role)
        if (signer is None or not isinstance(content,bytes) or not 1<=len(content)<=65536
                or not isinstance(signature,bytes) or not 1<=len(signature)<=8192):
            return {"trusted":False}
        actual=certificate_reader(content,signature)
        if actual!=signer["certificate_sha256"]:
            return {"trusted":False}
        return {"trusted":True,"role":role,"scope":approved["lab_scope"],"principal":signer["principal"],
                "key_sha256":actual}
    return verify
