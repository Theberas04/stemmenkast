# Maakt een schermafbeelding van het venster van de Stemmenkast-app.
#
#   pwsh -File windows\maak-vensteropname.ps1 -Exe "dist\Stemmenkast\Stemmenkast.exe" -Uit venster.png
#
# Alleen het venster zelf wordt vastgelegd, niet het hele scherm: op een
# bouwstraat-machine staat anders het welkomstscherm van Edge in beeld in plaats
# van de app. Het venster wordt opgezocht bij het proces zelf (EnumWindows plus
# proces-id) en niet op titel: een titelzoekopdracht leverde daar niets op, en dan
# weet je niet of de titel of het venster het probleem is. Daarom printen we ook
# wat er wél gevonden is.
param(
  [Parameter(Mandatory = $true)][string]$Exe,
  [Parameter(Mandatory = $true)][string]$Uit,
  [string]$Titel = "Stemmenkast",
  [int]$WachtSeconden = 25
)

$ErrorActionPreference = "Stop"

Add-Type @"
using System;
using System.Collections.Generic;
using System.Runtime.InteropServices;
using System.Text;

public class VensterZoeker {
  public delegate bool EnumProces(IntPtr venster, IntPtr gegevens);
  [DllImport("user32.dll")] public static extern bool EnumWindows(EnumProces terugroep, IntPtr gegevens);
  [DllImport("user32.dll")] public static extern uint GetWindowThreadProcessId(IntPtr venster, out uint proces);
  [DllImport("user32.dll", CharSet = CharSet.Unicode)] public static extern int GetWindowText(IntPtr venster, StringBuilder tekst, int maximum);
  [DllImport("user32.dll")] public static extern bool IsWindowVisible(IntPtr venster);
  [DllImport("user32.dll")] public static extern bool SetForegroundWindow(IntPtr venster);
  [DllImport("user32.dll")] public static extern bool ShowWindow(IntPtr venster, int opdracht);
  [DllImport("user32.dll")] public static extern bool GetWindowRect(IntPtr venster, out RECT vak);
  public struct RECT { public int Links; public int Boven; public int Rechts; public int Onder; }

  public static List<IntPtr> VanProces(uint gezocht) {
    List<IntPtr> gevonden = new List<IntPtr>();
    EnumWindows(delegate(IntPtr venster, IntPtr gegevens) {
      uint proces;
      GetWindowThreadProcessId(venster, out proces);
      if (proces == gezocht) { gevonden.Add(venster); }
      return true;
    }, IntPtr.Zero);
    return gevonden;
  }

  public static string TitelVan(IntPtr venster) {
    StringBuilder tekst = new StringBuilder(512);
    GetWindowText(venster, tekst, tekst.Capacity);
    return tekst.ToString();
  }

  public static List<string> ZichtbareTitels() {
    List<string> uit = new List<string>();
    EnumWindows(delegate(IntPtr venster, IntPtr gegevens) {
      if (IsWindowVisible(venster)) {
        string titel = TitelVan(venster);
        if (titel.Length > 0) { uit.Add(titel); }
      }
      return true;
    }, IntPtr.Zero);
    return uit;
  }
}
"@

$Exe = (Resolve-Path $Exe).Path
$Uit = [System.IO.Path]::GetFullPath((Join-Path (Get-Location) $Uit))
$env:STEMKAST_OPEN_BROWSER = "0"
# Ook de terugval op een app-venster uit: op de bouwstraat is er geen echt
# bureaublad, en een Edge-venster zou de vensterzoekopdracht in de war sturen.
$env:STEMKAST_APP_VENSTER = "0"

$info = New-Object System.Diagnostics.ProcessStartInfo
$info.FileName = $Exe
$info.WorkingDirectory = Split-Path $Exe
$info.UseShellExecute = $false
$proc = New-Object System.Diagnostics.Process
$proc.StartInfo = $info
[void]$proc.Start()
Write-Host "$(Get-Date -Format o) app gestart (pid $($proc.Id)), $WachtSeconden seconden wachten"
Start-Sleep -Seconds $WachtSeconden

$kandidaten = @([VensterZoeker]::VanProces([uint32]$proc.Id))
Write-Host "vensters van de app (pid $($proc.Id)): $($kandidaten.Count)"
foreach ($kandidaat in $kandidaten) {
  Write-Host "  $kandidaat '$([VensterZoeker]::TitelVan($kandidaat))'"
}

$venster = $kandidaten | Where-Object { [VensterZoeker]::TitelVan($_) -eq $Titel } | Select-Object -First 1
if (-not $venster) {
  $venster = $kandidaten | Where-Object { [VensterZoeker]::TitelVan($_).Length -gt 0 } | Select-Object -First 1
}
if (-not $venster) {
  Write-Host "Geen bruikbaar venster. Wat er wel zichtbaar is op deze machine:"
  foreach ($titel in [VensterZoeker]::ZichtbareTitels()) { Write-Host "  '$titel'" }
  taskkill /PID $proc.Id /T /F | Out-Null
  throw "De app heeft geen venster met de titel '$Titel'."
}

[void][VensterZoeker]::ShowWindow($venster, 5)
[void][VensterZoeker]::SetForegroundWindow($venster)
Start-Sleep -Seconds 2

$vak = New-Object VensterZoeker+RECT
[void][VensterZoeker]::GetWindowRect($venster, [ref]$vak)
$breed = $vak.Rechts - $vak.Links
$hoog = $vak.Onder - $vak.Boven
Write-Host "venster '$([VensterZoeker]::TitelVan($venster))' op $($vak.Links),$($vak.Boven) -- ${breed}x${hoog}"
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
