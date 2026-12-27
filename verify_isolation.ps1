<#
.SYNOPSIS
Disposably test two independent Multisim COM sessions.
Requires explicit -ConfirmDisposable and a licensed local Multisim 14.3.
Never use a real work design to validate isolation.
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory=$true)][string]$PythonExe,
    [Parameter(Mandatory=$true)][string]$OutputRoot,
    [Parameter(Mandatory=$true)][string]$SpiceTempRoot,
    [string]$SamplePath = (Join-Path $env:PUBLIC 'Documents\National Instruments\Circuit Design Suite 14.3\samples\Analyses\Pole Zero - Lowpass Filter.ms14'),
    [switch]$ConfirmDisposable
)
$ErrorActionPreference='Stop'
[Console]::OutputEncoding=[System.Text.Encoding]::UTF8
if (-not $ConfirmDisposable) { throw 'Use -ConfirmDisposable only after saving and closing unrelated Multisim work.' }
if ([IntPtr]::Size -ne 4) { throw 'Run this script with 32-bit Windows PowerShell.' }
if (Get-Process -ErrorAction SilentlyContinue | Where-Object {$_.ProcessName -match 'multisim|msinterface'}) {
    throw 'An existing Multisim process was detected; save and close it yourself before this test.'
}
if (-not (Test-Path -LiteralPath $PythonExe -PathType Leaf)) { throw 'Specify the full path to a Python with the official MCP SDK installed.' }
if (-not (Test-Path -LiteralPath $SamplePath -PathType Leaf) -or [IO.Path]::GetExtension($SamplePath) -ne '.ms14') { throw 'A disposable local .ms14 sample is required.' }
$sample=(Resolve-Path -LiteralPath $SamplePath).Path
$originalHash=(Get-FileHash -LiteralPath $sample -Algorithm SHA256).Hash
$root=Join-Path $OutputRoot ('isolation-' + [Guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $root | Out-Null
$source=Join-Path $root 'disposable-A.ms14'
Copy-Item -LiteralPath $sample -Destination $source
$initialHash=(Get-FileHash -LiteralPath $source -Algorithm SHA256).Hash
if($initialHash -ne $originalHash){throw 'Source copy verification failed.'}
$app=$null
try {
    $app=New-Object -ComObject MultisimInterface.MultisimApp
    $app.Connect() | Out-Null
    if(-not [bool]$app.IsConnected){throw 'Test COM instance did not connect.'}
    $c=$app.OpenFile($source)
    $t=$c.GetType()
    $get=[Reflection.BindingFlags]::GetProperty
    $set=[Reflection.BindingFlags]::SetProperty
    $before=[double]$t.InvokeMember('RLCValue',$get,$null,$c,@('R1'))
    $changed=$before + 123
    $t.InvokeMember('RLCValue',$set,$null,$c,@('R1',[double]$changed)) | Out-Null
    $observed=[double]$t.InvokeMember('RLCValue',$get,$null,$c,@('R1'))
    if ([Math]::Abs($observed-$changed) -gt 1e-8) { throw 'Could not establish the unsaved test change.' }
    if ((Get-FileHash -LiteralPath $source -Algorithm SHA256).Hash -ne $initialHash) { throw 'Disposable test input changed on disk.' }
    Write-Output ("A in-memory R1: {0} -> {1}; disk unchanged." -f $before,$observed)
    & $PythonExe -B -u -X utf8 (Join-Path $PSScriptRoot 'verify_sdk.py') --live --output-root (Join-Path $root 'B-runs') --spice-temp-root $SpiceTempRoot
    if ($LASTEXITCODE -ne 0) { throw 'Independent B verification failed.' }
    $after=[double]$t.InvokeMember('RLCValue',$get,$null,$c,@('R1'))
    if ([Math]::Abs($after-$changed) -gt 1e-8) { throw 'A unsaved value changed or was lost.' }
    if ([IO.Path]::GetFileName($c.FileName) -ne [IO.Path]::GetFileName($source)) { throw 'A circuit identity changed.' }
    if ((Get-FileHash -LiteralPath $source -Algorithm SHA256).Hash -ne $initialHash -or
        (Get-FileHash -LiteralPath $sample -Algorithm SHA256).Hash -ne $originalHash) { throw 'A or the original file changed on disk.' }
    Write-Output ("PASS independent session preservation: A retained R1={0}; circuit and hashes unchanged." -f $after)
} finally {
    # Only disconnect the disposable MultisimApp object created here.
    if ($null -ne $app) { try { $app.Disconnect() | Out-Null } catch { Write-Warning 'Could not close the disposable automation instance normally.' } }
}
