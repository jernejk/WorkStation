<#
.SYNOPSIS
  Stops a release if its Authenticode signature, publisher or timestamp is missing or invalid.
#>
param(
    [Parameter(Mandatory)][string]$Path,
    [Parameter(Mandatory)][ValidateNotNullOrEmpty()][string]$ExpectedPublisher
)
$ErrorActionPreference = "Stop"
if (-not (Test-Path -LiteralPath $Path -PathType Leaf)) { throw "Missing signed file: $Path" }
$signature = Get-AuthenticodeSignature -LiteralPath $Path
if ($signature.Status -ne "Valid") {
    throw "Invalid signature on ${Path}: $($signature.Status) - $($signature.StatusMessage)"
}
if (-not $signature.SignerCertificate -or -not $signature.TimeStamperCertificate) {
    throw "A signing certificate and timestamp are both required on $Path."
}
$publisher = $signature.SignerCertificate.GetNameInfo([System.Security.Cryptography.X509Certificates.X509NameType]::SimpleName, $false)
if ($publisher -cne $ExpectedPublisher) { throw "Unexpected signing publisher on $Path." }
Write-Output "Verified signature and timestamp: $Path"
