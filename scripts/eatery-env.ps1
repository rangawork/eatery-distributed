param(
    [Parameter(Position = 0)]
    [ValidateSet("load", "unload", "status")]
    [string]$Action = "load",

    [string]$EnvFile = ".env"
)

function Get-DotEnvKeys {
    param([string]$Path)
    if (-not (Test-Path $Path)) {
        throw "Env file not found: $Path"
    }
    $entries = @()
    Get-Content -Path $Path | ForEach-Object {
        $line = $_.Trim()
        if (-not $line -or $line.StartsWith("#")) { return }
        if ($line.StartsWith("export ")) {
            $line = $line.Substring(7).Trim()
        }
        $idx = $line.IndexOf("=")
        if ($idx -lt 1) { return }
        $key = $line.Substring(0, $idx).Trim()
        $val = $line.Substring($idx + 1).Trim()
        if (($val.StartsWith('"') -and $val.EndsWith('"')) -or ($val.StartsWith("'") -and $val.EndsWith("'"))) {
            if ($val.Length -ge 2) {
                $val = $val.Substring(1, $val.Length - 2)
            }
        }
        $entries += [PSCustomObject]@{ Key = $key; Value = $val }
    }
    return $entries
}

switch ($Action) {
    "load" {
        $entries = Get-DotEnvKeys -Path $EnvFile
        foreach ($entry in $entries) {
            Set-Item -Path "Env:$($entry.Key)" -Value $entry.Value
        }
        Write-Host "Loaded $($entries.Count) variables from '$EnvFile' into current session."
    }
    "unload" {
        $entries = Get-DotEnvKeys -Path $EnvFile
        $removed = 0
        foreach ($entry in $entries) {
            if (Test-Path "Env:$($entry.Key)") {
                Remove-Item -Path "Env:$($entry.Key)" -ErrorAction SilentlyContinue
                $removed++
            }
        }
        Write-Host "Removed $removed environment variables defined in '$EnvFile' from current session."
    }
    "status" {
        $entries = Get-DotEnvKeys -Path $EnvFile
        foreach ($entry in $entries) {
            $isSet = Test-Path "Env:$($entry.Key)"
            if ($entry.Key -match "KEY|SECRET|TOKEN|PASSWORD") {
                $state = if ($isSet) { "SET (hidden)" } else { "NOT SET" }
            } else {
                $state = if ($isSet) { "SET ($(Get-Item "Env:$($entry.Key)").Value)" } else { "NOT SET" }
            }
            Write-Host ("{0,-24} : {1}" -f $entry.Key, $state)
        }
    }
}
