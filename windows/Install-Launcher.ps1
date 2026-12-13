param([string]$LucentPath, [switch]$Remove, [switch]$BuildOnly)
$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot
$dir = Join-Path $env:LOCALAPPDATA 'Downlink\Launcher'
if ($BuildOnly) { $dir = Join-Path $root '.local\Launcher' }
$exe = Join-Path $dir 'Downlink.exe'
$backup = Join-Path $dir 'associations.json'
$key = Join-Path $env:LOCALAPPDATA 'Downlink\launcher.key'
$link = Join-Path ([Environment]::GetFolderPath('Programs')) 'Downlink Settings.lnk'
$python = Join-Path $root '.venv\Scripts\python.exe'
$registry = [Microsoft.Win32.Registry]::CurrentUser
$classes = 'Software\Classes'
$settings = 'Software\Downlink'
$command = '"' + $exe + '" "%1"'
$values = [Collections.ArrayList]::new()

function Add-Mapping([string]$Path, [string]$Name, [string]$Value) {
    $entry = $registry.OpenSubKey($Path)
    $old = if ($entry) { $entry.GetValue($Name); $entry.Close() }
    [void]$values.Add([ordered]@{Path=$Path; Name=$Name; Value=$Value; Old=$old})
}
function Notify-Shell {
    if (-not ('DownlinkShell' -as [type])) {
        Add-Type 'using System; using System.Runtime.InteropServices;
        public class DownlinkShell {
            [DllImport("shell32.dll")] public static extern void SHChangeNotify(int e, uint f, IntPtr a, IntPtr b);
        }'
    }
    [DownlinkShell]::SHChangeNotify(0x08000000,0,[IntPtr]::Zero,[IntPtr]::Zero)
}

if ($Remove) {
    if ($BuildOnly) { throw 'Choose one operation.' }
    $previous = Get-Content -LiteralPath $backup -Raw | ConvertFrom-Json
    foreach ($item in $previous) {
        $entry = $registry.OpenSubKey($item.Path,$true)
        if (!$entry) { continue }
        if ($entry.GetValue($item.Name) -ceq $item.Value) {
            if ($null -eq $item.Old) { $entry.DeleteValue($item.Name,$false) }
            else { $entry.SetValue($item.Name,$item.Old) }
        }
        $entry.Close()
    }
    foreach ($item in ($previous | Sort-Object { $_.Path.Length } -Descending)) {
        $entry = $registry.OpenSubKey($item.Path)
        if (!$entry) { continue }
        $empty = !$entry.ValueCount -and !$entry.SubKeyCount
        $entry.Close()
        if ($empty) { $registry.DeleteSubKey($item.Path,$false) }
    }
    & $python "$root\manage.py" revoke windows-launcher
    if ($LASTEXITCODE) { throw 'Could not revoke launcher key.' }
    foreach ($file in @($link,$key,$exe,$backup)) {
        if (Test-Path -LiteralPath $file) { Remove-Item -LiteralPath $file }
    }
    Notify-Shell
    return
}

[void][IO.Directory]::CreateDirectory($dir)
& "$env:WINDIR\Microsoft.NET\Framework64\v4.0.30319\csc.exe" /nologo /target:winexe "/out:$exe" "/win32icon:$PSScriptRoot\Downlink.ico" /r:System.Net.Http.dll /r:System.Security.dll /r:System.Windows.Forms.dll /r:System.Drawing.dll "$PSScriptRoot\Downlink.cs"
if ($LASTEXITCODE) { throw 'Launcher build failed.' }
if ($BuildOnly) { return }
if ($LucentPath) {
    $browser = Get-Item -LiteralPath $LucentPath
    if ($browser.Extension -ne '.exe') { throw 'Choose the Lucent executable.' }
    $registry.CreateSubKey($settings).SetValue('LucentPath',$browser.FullName)
}
if (!(Test-Path -LiteralPath $key)) {
    Add-Type -AssemblyName System.Security
    Push-Location $root
    try {
        $token = & $python -c "import manage; print(manage.issue('windows-launcher','launch'))"
        if ($LASTEXITCODE -or !$token) { throw 'Could not issue launcher key.' }
        $protected = [Security.Cryptography.ProtectedData]::Protect([Text.Encoding]::UTF8.GetBytes($token),$null,[Security.Cryptography.DataProtectionScope]::CurrentUser)
        [IO.File]::WriteAllBytes($key,$protected)
    } finally { Pop-Location }
}

Add-Mapping "$classes\.torrent" '' 'Downlink.Torrent'
Add-Mapping "$classes\.torrent\OpenWithProgids" 'Downlink.Torrent' ''
$ext = [Microsoft.Win32.Registry]::ClassesRoot.OpenSubKey('.torrent')
$prior = if ($ext) { $ext.GetValue(''); $ext.Close() }
if ($prior -and $prior -ne 'Downlink.Torrent') { Add-Mapping "$classes\.torrent\OpenWithProgids" $prior '' }
Add-Mapping "$classes\Downlink.Torrent" '' 'Downlink torrent'
foreach ($id in @('Downlink.Magnet','magnet')) {
    Add-Mapping "$classes\$id" '' 'URL:Downlink Magnet'
    Add-Mapping "$classes\$id" 'URL Protocol' ''
}
Add-Mapping "$classes\Applications\Downlink.exe" 'FriendlyAppName' 'Downlink'
Add-Mapping "$classes\Applications\Downlink.exe\SupportedTypes" '.torrent' ''
foreach ($id in @('Downlink.Torrent','Downlink.Magnet','magnet','Applications\Downlink.exe')) {
    Add-Mapping "$classes\$id\DefaultIcon" '' "$exe,0"
    Add-Mapping "$classes\$id\shell\open\command" '' $command
}
$verb = "$classes\SystemFileAssociations\.torrent\shell\Downlink"
Add-Mapping $verb '' 'Open with Downlink'
Add-Mapping $verb 'Icon' "$exe,0"
Add-Mapping "$verb\command" '' $command
Add-Mapping "$settings\Capabilities" 'ApplicationName' 'Downlink'
Add-Mapping "$settings\Capabilities" 'ApplicationDescription' 'Open torrents and magnets in Downlink'
Add-Mapping "$settings\Capabilities\FileAssociations" '.torrent' 'Downlink.Torrent'
Add-Mapping "$settings\Capabilities\URLAssociations" 'magnet' 'Downlink.Magnet'
Add-Mapping 'Software\RegisteredApplications' 'Downlink' "$settings\Capabilities"
if (!(Test-Path -LiteralPath $backup)) { $values | ConvertTo-Json | Set-Content -LiteralPath $backup -Encoding UTF8 }
foreach ($item in $values) {
    $entry = $registry.CreateSubKey($item.Path)
    $entry.SetValue($item.Name,$item.Value)
    $entry.Close()
}
$shortcut = (New-Object -ComObject WScript.Shell).CreateShortcut($link)
$shortcut.TargetPath = $exe
$shortcut.Save()
Notify-Shell
