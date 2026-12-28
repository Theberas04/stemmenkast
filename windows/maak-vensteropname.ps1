# Maakt een schermafbeelding van het venster van de Stemmenkast-app.
#
#   pwsh -File windows\maak-vensteropname.ps1 -Exe "dist\Stemmenkast\Stemmenkast.exe" -Uit venster.png
#
# Alleen het venster zelf wordt vastgelegd, niet het hele scherm: op een
# bouwstraat-machine staat anders het welkomstscherm van Edge in beeld in plaats
# van de app. Met FindWindow zoeken we het venster op zijn titel, zetten het naar
# voren en gebruiken zijn eigen afmetingen voor de opname.
param(
  [Parameter(Mandatory = $true)][string]$Exe,
  [Parameter(Mandatory = $true)][string]$Uit,
  [string]$Titel = "Stemmenkast",
  [int]$WachtSeconden = 25
)

$ErrorActionPreference = "Stop"

Add-Type @"
using System;
using System.Runtime.InteropServices;
public class StemmenkastVenster {
  [DllImport("user32.dll", CharSet=CharSet.Unicode)] public static extern IntPtr FindWindow(string klasse, string titel);
  [DllImport("user32.dll")] public static extern bool SetForegroundWindow(IntPtr venster);
  [DllImport("user32.dll")] public static extern bool ShowWindow(IntPtr venster, int opdracht);
  [DllImport("user32.dll")] public static extern bool GetWindowRect(IntPtr venster, out RECT vak);
  public struct RECT { public int Links; public int Boven; public int Rechts; public int Onder; }
}
"@

$Exe = (Resolve-Path $Exe).Path
$Uit = [System.IO.Path]::GetFullPath((Join-Path (Get-Location) $Uit))
$env:STEMKAST_OPEN_BROWSER = "0"

$info = New-Object System.Diagnostics.ProcessStartInfo
$info.FileName = $Exe
$info.WorkingDirectory = Split-Path $Exe
$info.UseShellExecute = $false
$proc = New-Object System.Diagnostics.Process
$proc.StartInfo = $info
[void]$proc.Start()
Write-Host "$(Get-Date -Format o) app gestart (pid $($proc.Id)), $WachtSeconden seconden wachten"
Start-Sleep -Seconds $WachtSeconden

$venster = [StemmenkastVenster]::FindWindow($null, $Titel)
if ($venster -eq [IntPtr]::Zero) {
  taskkill /PID $proc.Id /T /F | Out-Null
  throw "Het venster '$Titel' staat niet open."
}
[void][StemmenkastVenster]::ShowWindow($venster, 5)
[void][StemmenkastVenster]::SetForegroundWindow($venster)
Start-Sleep -Seconds 2

$vak = New-Object StemmenkastVenster+RECT
[void][StemmenkastVenster]::GetWindowRect($venster, [ref]$vak)
$breed = $vak.Rechts - $vak.Links
$hoog = $vak.Onder - $vak.Boven
Write-Host "venster op $($vak.Links),$($vak.Boven) -- ${breed}x${hoog}"
if ($breed -lt 200 -or $hoog -lt 200) {
  taskkill /PID $proc.Id /T /F | Out-Null
  throw "Het venster is te klein om een schermafbeelding van te maken: ${breed}x${hoog}"
}

Add-Type -AssemblyName System.Drawing
$bmp = New-Object System.Drawing.Bitmap $breed, $hoog
$g = [System.Drawing.Graphics]::FromImage($bmp)
$g.CopyFromScreen($vak.Links, $vak.Boven, 0, 0, (New-Object System.Drawing.Size $breed, $hoog))
$bmp.Save($Uit, [System.Drawing.Imaging.ImageFormat]::Png)
$g.Dispose()
$bmp.Dispose()

taskkill /PID $proc.Id /T /F | Out-Null
$grootte = (Get-Item $Uit).Length
Write-Host "screenshot: $Uit ($grootte bytes, ${breed}x${hoog})"
if ($grootte -lt 5000) { throw "De schermafbeelding is verdacht klein ($grootte bytes)." }
