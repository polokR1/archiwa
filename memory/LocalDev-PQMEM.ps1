param(
    [string]$Archive,
    [string]$Question,
    [string]$Project = (Join-Path $PSScriptRoot '..\..\..\local AI\LocalDev-AI-PoloqP'),
    [string]$Model,
    [ValidateSet('auto', 'cpu', 'vulkan', 'vulkan10')][string]$Backend = 'auto',
    [string]$ManifestSHA256
)
$ErrorActionPreference = 'Stop'
if (!$Archive) {
    Add-Type -AssemblyName System.Windows.Forms
    $dialog = [System.Windows.Forms.OpenFileDialog]::new()
    $dialog.Title = 'PoloqP | Wybierz pamięć dla LocalDev AI'
    $dialog.Filter = 'Pamięć PoloqP (*.pqmem)|*.pqmem'
    if ($dialog.ShowDialog() -ne 'OK') { return }
    $Archive = $dialog.FileName
    $dialog.Dispose()
}
$Project = (Resolve-Path -LiteralPath $Project).Path
$arguments = @('-B', '-X', 'utf8', (Join-Path $PSScriptRoot 'localdev.py'), (Resolve-Path -LiteralPath $Archive).Path, '--project', $Project)
if ($Question) { $arguments += @('--question', $Question) }
$arguments += @('--backend', $Backend)
if ($Model) { $arguments += @('--model', $Model) }
if ($ManifestSHA256) { $arguments += @('--manifest-sha256', $ManifestSHA256) }
$saved = $env:PYTHONPATH
try {
    $env:PYTHONPATH = Join-Path $Project '.venv\Lib\site-packages'
    & python @arguments
    if ($LASTEXITCODE -ne 0) { throw 'Nie udało się otworzyć sesji. Sprawdź paczkę, Python 3.14 oraz instalację LocalDev AI.' }
} finally {
    $env:PYTHONPATH = $saved
}
