param(
    [string]$MsvcVersion = '14.44.35207',
    [string]$WindowsSdkVersion = '10.0.26100.0',
    [string]$OutputDirectory,
    [ValidatePattern('^[0-9A-Fa-f]{40}$')][string]$CodeSigningThumbprint,
    [uri]$TimestampUrl
)
$ErrorActionPreference = 'Stop'
Push-Location (Split-Path -Parent $PSScriptRoot)
try {
    $evidence = New-Item -ItemType Directory -Force -Path 'build/evidence'
    $version = (Get-Content -LiteralPath 'version.txt' -Raw).Trim()
    $output = "./dist/$version"
    $signOptions = @{}
    $signing = 'unsigned'
    if ([bool]$CodeSigningThumbprint -ne [bool]$TimestampUrl) {
        throw 'Signing requires both CodeSigningThumbprint and TimestampUrl.'
    }
    if ($CodeSigningThumbprint) {
        $output = "./dist/authenticode/$version"
        $signOptions = @{ CodeSigningThumbprint = $CodeSigningThumbprint; TimestampUrl = $TimestampUrl }
    }
    if ($OutputDirectory) { $output = $OutputDirectory }
    $commit = (& git rev-parse HEAD).Trim()
    if ($LASTEXITCODE -ne 0) { throw 'Cannot identify the source commit.' }
    if (& git status --porcelain --untracked-files=normal) {
        throw 'Commit source changes before producing CI provenance.'
    }
    & ./build.ps1 -Smoke -Package -OutputDirectory $output -MsvcVersion $MsvcVersion -WindowsSdkVersion $WindowsSdkVersion @signOptions *>&1 |
        Tee-Object -FilePath "$evidence/build.log"
    foreach ($name in 'Archiwa.exe', 'Archiwa-Setup-x64.exe') {
        if ((Get-Item -LiteralPath "$output/$name").VersionInfo.FileVersion -ne $version) {
            throw "$name does not contain version $version."
        }
    }
    & python ./tests/verify-packages.py $output *>&1 | Tee-Object -FilePath "$evidence/packages.log"
    if ($LASTEXITCODE -ne 0) { throw 'Package verification failed.' }
    & python -B -X utf8 ./tests/test_engine.py *>&1 | Tee-Object -FilePath "$evidence/engine.log"
    if ($LASTEXITCODE -ne 0) { throw 'Engine or PQMEM verification failed.' }
    & python -B -X utf8 ./tests/test_formats.py *>&1 | Tee-Object -FilePath "$evidence/formats.log"
    if ($LASTEXITCODE -ne 0) { throw 'Archive format verification failed.' }
    & python -B -X utf8 ./tests/test_pqmodel.py *>&1 | Tee-Object -FilePath "$evidence/pqmodel.log"
    if ($LASTEXITCODE -ne 0) { throw 'PQMODEL verification failed.' }
    & python ./tests/verify-windows.py $output *>&1 | Tee-Object -FilePath "$evidence/windows-tests.log"
    if ($LASTEXITCODE -ne 0) { throw 'Windows application regression tests failed.' }
    $runtimeStatus = 'passed'
    $signedTargets = @('Archiwa.exe', 'Archiwa-Setup-x64.exe', "Archiwa-$version-x64.msi")
    $command = "./build.ps1 -Smoke -Package -OutputDirectory $output -MsvcVersion $MsvcVersion -WindowsSdkVersion $WindowsSdkVersion"
    foreach ($name in $signedTargets) {
        $sig = Get-AuthenticodeSignature -LiteralPath "$output/$name"
        if ($CodeSigningThumbprint) {
            if ($sig.Status -ne 'Valid' -or $sig.SignerCertificate.Thumbprint -ne $CodeSigningThumbprint -or
                !$sig.TimeStamperCertificate) { throw "Signature or timestamp mismatch for $name." }
        } elseif ($sig.Status -ne 'NotSigned') { throw "Unexpected signature status for $name ($($sig.Status))." }
    }
    if ($CodeSigningThumbprint) {
        $signing = [ordered]@{
            type = 'Authenticode'
            timestamp = 'RFC 3161'
            verifiedFiles = $signedTargets
            certificateThumbprint = $CodeSigningThumbprint
            storePreview = 'unsigned'
        }
        $command += " -CodeSigningThumbprint $CodeSigningThumbprint -TimestampUrl '$($TimestampUrl.AbsoluteUri)'"
    }
    $artifacts = @('Przyklad.pqmem', 'Archiwa.exe', 'Archiwa-Setup-x64.exe', "Archiwa-$version-x64.msi", "Archiwa-$version-Store-Preview-x64.msix")
    $hashes = @($artifacts | ForEach-Object {
        $item = Get-Item -LiteralPath "$output/$_"
        [ordered]@{ name = $_; bytes = $item.Length; sha256 = (Get-FileHash -LiteralPath $item.FullName -Algorithm SHA256).Hash.ToLowerInvariant() }
    })
    $provenance = [ordered]@{
        schemaVersion = 1
        sourceCommit = $commit
        sourceRef = $env:GITHUB_REF
        sourceTreeClean = $true
        version = $version
        buildCommand = $command
        toolchain = Get-Content -LiteralPath 'build/build-environment.json' -Raw | ConvertFrom-Json
        python = (& python --version | Out-String).Trim()
        powershell = $PSVersionTable.PSVersion.ToString()
        operatingSystem = [Environment]::OSVersion.VersionString
        runnerImage = $env:ImageOS
        runnerImageVersion = $env:ImageVersion
        runUrl = if ($env:GITHUB_RUN_ID) { "$env:GITHUB_SERVER_URL/$env:GITHUB_REPOSITORY/actions/runs/$env:GITHUB_RUN_ID" } else { $null }
        runAttempt = $env:GITHUB_RUN_ATTEMPT
        packageVerification = 'passed: x64, versions, real EXE/MSI/MSIX payloads and installer lifecycle'
        windowsApplicationTests = $runtimeStatus
        signing = $signing
        byteForByteReproducibility = 'not established: PE timestamps and MSI package UUIDs may vary'
        artifacts = $hashes
    }
    $provenance | ConvertTo-Json -Depth 8 | Set-Content -LiteralPath "$output/build-provenance.json" -Encoding utf8
    $hashes | ForEach-Object { "$($_.sha256)  $($_.name)" } | Set-Content -LiteralPath "$output/SHA256SUMS.txt" -Encoding ascii
    $summary = "Built Archiwa $version at $commit. Package verification passed. Windows application tests: $runtimeStatus. This run does not publish a release."
    Write-Host $summary
    if ($env:GITHUB_STEP_SUMMARY) { $summary | Add-Content -LiteralPath $env:GITHUB_STEP_SUMMARY }
} finally {
    Pop-Location
}
