[CmdletBinding()]
param([string]$InstallDir = 'C:\Program Files\SOLIDWORKS Corp\SOLIDWORKS', [switch]$VerifyOnly)
$ErrorActionPreference = 'Stop'
if ($PSVersionTable.PSEdition -ne 'Desktop' -or -not [Environment]::Is64BitProcess -or
    [Threading.Thread]::CurrentThread.ApartmentState -ne 'STA') {
    throw 'Run 64-bit Windows PowerShell 5.1 with -STA.'
}
$cadApps = @(Get-Process -Name SLDWORKS -ErrorAction SilentlyContinue)
if ($cadApps.Count -ne 1) { throw 'Open one SOLIDWORKS instance before building.' }
$assemblies = @('SolidWorks.Interop.sldworks.dll','SolidWorks.Interop.swconst.dll') |
    ForEach-Object { Join-Path $InstallDir $_ }
foreach ($assembly in $assemblies) { Add-Type -Path $assembly }
Add-Type -Path (Join-Path $PSScriptRoot 'BuildChess.cs') -ReferencedAssemblies ($assemblies + @('System.dll','System.Core.dll')) -WarningAction SilentlyContinue
$repo = Split-Path $PSScriptRoot
if($VerifyOnly) { $repo = 'check|' + $repo }
[SolidWorksTask]::RunLocal($repo) | ConvertTo-Json -Depth 5
