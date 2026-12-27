param(
  [Parameter(Mandatory = $true)]
  [string]$ActionJsonBase64
)

$ErrorActionPreference = "Stop"
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)
$OutputEncoding = [System.Text.UTF8Encoding]::new($false)

function Write-JsonResult {
  param([object]$Value)
  $Value | ConvertTo-Json -Depth 20 -Compress
}

function Convert-ToArray {
  param([object]$Value)
  if ($null -eq $Value) {
    return @()
  }
  return @($Value)
}

function New-MultisimApp {
  $app = New-Object -ComObject MultisimInterface.MultisimApp
  $app.Connect() | Out-Null
  if (-not [bool]$app.IsConnected) { throw "Multisim automation did not connect; verify installation and licensing." }
  return $app
}

function Get-StringValue {
  param(
    [object]$Object,
    [string]$Name,
    [string]$Default = ""
  )
  if ($null -eq $Object) {
    return $Default
  }
  $property = $Object.PSObject.Properties[$Name]
  if ($null -eq $property -or $null -eq $property.Value) {
    return $Default
  }
  return [string]$property.Value
}

function Get-DoubleValue {
  param(
    [object]$Object,
    [string]$Name,
    [double]$Default = 0
  )
  if ($null -eq $Object) {
    return $Default
  }
  $property = $Object.PSObject.Properties[$Name]
  if ($null -eq $property -or $null -eq $property.Value) {
    return $Default
  }
  return [double]$property.Value
}

function Get-IntValue {
  param(
    [object]$Object,
    [string]$Name,
    [int]$Default = 0
  )
  if ($null -eq $Object) {
    return $Default
  }
  $property = $Object.PSObject.Properties[$Name]
  if ($null -eq $property -or $null -eq $property.Value) {
    return $Default
  }
  return [int]$property.Value
}

function Invoke-Connect {
  $app = New-MultisimApp
  return [pscustomobject]@{
    ok = $true
    action = "connect"
    isConnected = [bool]$app.IsConnected
    versionInfo = [string]$app.VersionInfo
    path = [string]$app.Path
    lastErrorMessage = [string]$app.LastErrorMessage
  }
}

function Invoke-ExportCircuit {
  param([object]$ActionArgs)

  $samplePath = Get-StringValue $ActionArgs "sample_path"
  $outputDir = Get-StringValue $ActionArgs "output_dir" $PSScriptRoot

  if ([string]::IsNullOrWhiteSpace($samplePath)) {
    throw "sample_path is required"
  }
  if (-not (Test-Path -LiteralPath $samplePath)) {
    throw "sample_path does not exist: $samplePath"
  }

  New-Item -ItemType Directory -Path $outputDir -Force | Out-Null

  $app = New-MultisimApp
  $circuit = $app.OpenFile($samplePath)
  if ($null -eq $circuit) {
    throw "OpenFile returned null for: $samplePath"
  }

  $imagePath = Join-Path $outputDir "circuit.png"
  $netlistPath = Join-Path $outputDir "circuit.net"
  if ((Test-Path -LiteralPath $imagePath) -or (Test-Path -LiteralPath $netlistPath)) {
    throw "Refusing to overwrite existing export files"
  }

  $circuit.GetCircuitImage(0, $imagePath) | Out-Null
  $circuit.ReportNetlist($true, 0, $netlistPath) | Out-Null

  $components = @()
  $outputs = @()
  $inputs = @()
  $componentError = ""
  $outputError = ""
  $inputError = ""

  try {
    $components = Convert-ToArray $circuit.EnumComponents(0)
  } catch {
    $componentError = $_.Exception.Message
  }
  try {
    $outputs = Convert-ToArray $circuit.EnumOutputs(0)
  } catch {
    $outputError = $_.Exception.Message
  }
  try {
    $inputs = Convert-ToArray $circuit.EnumInputs(0)
  } catch {
    $inputError = $_.Exception.Message
  }

  return [pscustomobject]@{
    ok = ([System.IO.File]::Exists($imagePath) -and [System.IO.File]::Exists($netlistPath) -and
          (Get-Item -LiteralPath $imagePath).Length -gt 0 -and (Get-Item -LiteralPath $netlistPath).Length -gt 0)
    action = "export_circuit"
    circuitName = [string]$circuit.CircuitName
    fileName = [string]$circuit.FileName
    appVersion = [string]$app.VersionInfo
    simulationState = [int]$circuit.SimulationState
    imagePath = $imagePath
    imageExists = [System.IO.File]::Exists($imagePath)
    imageLength = if ([System.IO.File]::Exists($imagePath)) { (Get-Item -LiteralPath $imagePath).Length } else { 0 }
    netlistPath = $netlistPath
    netlistExists = [System.IO.File]::Exists($netlistPath)
    netlistLength = if ([System.IO.File]::Exists($netlistPath)) { (Get-Item -LiteralPath $netlistPath).Length } else { 0 }
    components = $components
    componentCount = $components.Count
    componentError = $componentError
    outputs = $outputs
    outputCount = $outputs.Count
    outputError = $outputError
    inputs = $inputs
    inputCount = $inputs.Count
    inputError = $inputError
    lastErrorMessage = [string]$circuit.LastErrorMessage
  }
}

function Invoke-RunAcSingleFrequency {
  param([object]$ActionArgs)

  $samplePath = Get-StringValue $ActionArgs "sample_path"
  $outputName = Get-StringValue $ActionArgs "output_name" "V(Probe_Vo)"
  $frequencyHz = Get-DoubleValue $ActionArgs "frequency_hz" 1000

  if ([string]::IsNullOrWhiteSpace($samplePath)) {
    throw "sample_path is required"
  }
  if (-not (Test-Path -LiteralPath $samplePath)) {
    throw "sample_path does not exist: $samplePath"
  }

  $app = New-MultisimApp
  $circuit = $app.OpenFile($samplePath)
  if ($null -eq $circuit) {
    throw "OpenFile returned null for: $samplePath"
  }

  [string[]]$selectedOutputs = @($outputName)
  $circuit.DoACSingleFrequency($frequencyHz, $selectedOutputs) | Out-Null

  $ready = $false
  for ($i = 0; $i -lt 40; $i++) {
    $ready = [bool]$circuit.OutputReady($outputName)
    if ($ready) {
      break
    }
    Start-Sleep -Milliseconds 250
  }

  $data = $null
  $method = 0
  if ($ready) {
    $circuit.GetOutputData($outputName, [ref]$data, [ref]$method) | Out-Null
  }

  $stopError = ""
  try {
    if ([int]$circuit.SimulationState -ne 0) {
      $circuit.StopSimulation() | Out-Null
    }
  } catch {
    $stopError = $_.Exception.Message
  }

  return [pscustomobject]@{
    ok = ($ready -and $null -ne $data -and (Convert-ToArray $data).Count -gt 0)
    action = "run_ac_single_frequency"
    circuitName = [string]$circuit.CircuitName
    fileName = [string]$circuit.FileName
    appVersion = [string]$app.VersionInfo
    outputName = $outputName
    frequencyHz = $frequencyHz
    ready = $ready
    method = $method
    data = Convert-ToArray $data
    simulationState = [int]$circuit.SimulationState
    stopError = $stopError
    lastErrorMessage = [string]$circuit.LastErrorMessage
  }
}

function Invoke-RunSpiceNetlist {
  param([object]$ActionArgs)

  $netlistPath = Get-StringValue $ActionArgs "netlist_path"
  $outputDir = Get-StringValue $ActionArgs "output_dir" $PSScriptRoot
  $tempDir = Get-StringValue $ActionArgs "temp_dir"
  if ([string]::IsNullOrWhiteSpace($tempDir)) { throw "An isolated temporary directory is required" }
  $waitMs = Get-IntValue $ActionArgs "wait_ms" 1500
  $commandsProperty = $ActionArgs.PSObject.Properties["commands"]
  $commands = @()
  if ($null -ne $commandsProperty) {
    $commands = Convert-ToArray $commandsProperty.Value
  }

  if ([string]::IsNullOrWhiteSpace($netlistPath)) {
    throw "netlist_path is required"
  }
  if (-not (Test-Path -LiteralPath $netlistPath)) {
    throw "netlist_path does not exist: $netlistPath"
  }
  if ($commands.Count -eq 0) {
    $commands = @("op", 'print $vout $vin')
  }

  New-Item -ItemType Directory -Path $outputDir -Force | Out-Null
  New-Item -ItemType Directory -Path $tempDir -Force | Out-Null

  $runId = [System.Guid]::NewGuid().ToString("N")
  $safeNetlistPath = Join-Path $tempDir "circuit-$runId.cir"
  $commandPath = Join-Path $tempDir "script-$runId.cmd"
  $logPath = Join-Path $tempDir "sim-$runId.log"
  $outputCommandPath = Join-Path $outputDir "spice.cmd"
  $outputLogPath = Join-Path $outputDir "spice.log"

  foreach ($target in @($safeNetlistPath, $commandPath, $logPath, $outputCommandPath, $outputLogPath)) {
    if (Test-Path -LiteralPath $target) { throw "Refusing to overwrite an existing run file" }
  }
  Copy-Item -LiteralPath $netlistPath -Destination $safeNetlistPath
  $sourceLine = "source " + ($safeNetlistPath -replace "\\", "/")
  $commandLines = @($sourceLine) + $commands
  $commandLines | Set-Content -LiteralPath $commandPath -Encoding ASCII
  $commandLines | Set-Content -LiteralPath $outputCommandPath -Encoding ASCII

  $app = New-MultisimApp
  $circuit = $app.NewFile()
  if ($null -eq $circuit) {
    throw "NewFile returned null"
  }

  $circuit.DoCommandLine($commandPath, $logPath) | Out-Null
  if ($waitMs -gt 0) {
    Start-Sleep -Milliseconds $waitMs
  }

  $logText = ""
  $logReadError = ""
  if ([System.IO.File]::Exists($logPath)) {
    for ($i = 0; $i -lt 40; $i++) {
      try {
        $bytes = [System.IO.File]::ReadAllBytes($logPath)
        $logText = [System.Text.Encoding]::Default.GetString($bytes)
        break
      } catch {
        $logReadError = $_.Exception.Message
        Start-Sleep -Milliseconds 250
      }
    }
  }

  $logCopyError = ""
  if ([System.IO.File]::Exists($logPath)) {
    for ($i = 0; $i -lt 40; $i++) {
      try {
        Copy-Item -LiteralPath $logPath -Destination $outputLogPath
        $logCopyError = ""
        break
      } catch {
        $logCopyError = $_.Exception.Message
        Start-Sleep -Milliseconds 250
      }
    }
  }

  $errorLines = @()
  $warningLines = @()
  if (-not [string]::IsNullOrEmpty($logText)) {
    $errorLines = @($logText -split "`r?`n" | Where-Object { $_ -match "Error:" } | Select-Object -First 20)
    $warningLines = @($logText -split "`r?`n" | Where-Object { $_ -match "Warning:" } | Select-Object -First 20)
  }

  $logExcerpt = $logText
  if ($logExcerpt.Length -gt 2500) {
    $logExcerpt = $logExcerpt.Substring(0, 2500)
  }
  $logTail = $logText
  if ($logTail.Length -gt 2500) {
    $logTail = $logTail.Substring($logTail.Length - 2500)
  }

  return [pscustomobject]@{
    ok = ($errorLines.Count -eq 0 -and $logText.Length -gt 0 -and [System.IO.File]::Exists($outputLogPath) -and -not $logCopyError)
    action = "run_spice_netlist"
    netlistPath = $netlistPath
    safeNetlistPath = $safeNetlistPath
    commandPath = $commandPath
    outputCommandPath = $outputCommandPath
    logPath = $logPath
    outputLogPath = $outputLogPath
    logExists = [System.IO.File]::Exists($logPath)
    logLength = if ([System.IO.File]::Exists($logPath)) { (Get-Item -LiteralPath $logPath).Length } else { 0 }
    outputLogExists = [System.IO.File]::Exists($outputLogPath)
    logReadError = $logReadError
    logCopyError = $logCopyError
    appVersion = [string]$app.VersionInfo
    circuitName = [string]$circuit.CircuitName
    commands = $commands
    errorLines = $errorLines
    warningLines = $warningLines
    logExcerpt = $logExcerpt
    logTail = $logTail
    lastErrorMessage = [string]$circuit.LastErrorMessage
  }
}

try {
  $json = [System.Text.Encoding]::UTF8.GetString([System.Convert]::FromBase64String($ActionJsonBase64))
  $request = $json | ConvertFrom-Json
  $action = Get-StringValue $request "action"
  $args = $request.PSObject.Properties["args"].Value

  switch ($action) {
    "connect" {
      Write-JsonResult (Invoke-Connect)
    }
    "export_circuit" {
      Write-JsonResult (Invoke-ExportCircuit $args)
    }
    "run_ac_single_frequency" {
      Write-JsonResult (Invoke-RunAcSingleFrequency $args)
    }
    "run_spice_netlist" {
      Write-JsonResult (Invoke-RunSpiceNetlist $args)
    }
    default {
      throw "Unsupported action: $action"
    }
  }
} catch {
  Write-JsonResult ([pscustomobject]@{
    ok = $false
    action = ""
    error = $_.Exception.Message
    script = $MyInvocation.MyCommand.Path
  })
  exit 1
}
