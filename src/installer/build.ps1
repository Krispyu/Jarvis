# Собирает Jarvis-setup.exe для друзей встроенным в Windows компилятором C#,
# а в папку github кладёт update.zip и version.txt для кнопки «Обновить».
# Новая версия: поменяй VERSION в app\jarvis\update.py и запусти этот файл. -Update пропускает сам установщик.
# В установщик идёт только GigaAM: она работает на любом процессоре. Whisper и библиотеки NVIDIA (2 ГБ) не кладём.
param([switch]$Test, [switch]$Update)   # -Test ставит отдельную копию JarvisTest, настоящую не трогает
$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot
$src = (Resolve-Path "$root\..\Jarvis").Path   # без «..», иначе robocopy не узнает папку-исключение
$obj = "$root\obj"
$csc = "$env:WINDIR\Microsoft.NET\Framework64\v4.0.30319"
$out = if ($Test) { "$obj\Jarvis-setup-test.exe" } else { "$root\..\Jarvis-setup.exe" }
if (-not (Test-Path "$src\app\models\gigaam-v4\config.json")) { throw 'Нет модели в app\models\gigaam-v4' }
if (Test-Path "$obj\payload") { Remove-Item "$obj\payload" -Recurse -Force }
$pay = New-Item -ItemType Directory -Force "$obj\payload"

function Build-Exe($target, $extra) {
    & "$csc\csc.exe" /nologo /target:winexe /platform:x64 /optimize+ /codepage:65001 "/lib:$csc\WPF" "/out:$target" "/win32icon:$src\app\jarvis.ico" `
        $extra $(if ($Test) { '/define:TEST' }) /r:System.dll /r:System.Core.dll /r:System.IO.Compression.dll /r:System.IO.Compression.FileSystem.dll `
        /r:System.Xaml.dll /r:WindowsBase.dll /r:PresentationCore.dll /r:PresentationFramework.dll "$root\Setup.cs" "$obj\Version.cs"
    if ($LASTEXITCODE) { throw "Не собрался $target" }
}
function Get-Constant($name) {
    [regex]::Match([IO.File]::ReadAllText("$src\app\jarvis\update.py"), "(?m)^$name = `"?([\d.]+)").Groups[1].Value
}
function Copy-Tree($from, $to, $exclude) {
    robocopy $from $to /E /NFL /NDL /NJH /NJS /NP /XD __pycache__ $exclude | Out-Null
    if ($LASTEXITCODE -ge 8) { throw "Не скопировалось: $from" }
}

Add-Type -AssemblyName System.IO.Compression.FileSystem
$version = Get-Constant VERSION
[IO.File]::WriteAllText("$obj\Version.cs", "[assembly: System.Reflection.AssemblyVersion(`"$version`")]")
if (-not $Test) {
    $hub = "$root\..\github"
    New-Item -ItemType Directory -Force $hub | Out-Null
    if (Test-Path "$hub\src\jarvis") { Remove-Item "$hub\src\jarvis" -Recurse -Force }   # чтобы удалённые файлы не оставались
    Copy-Tree "$src\app\jarvis" "$hub\src\jarvis"
    Copy-Tree $root "$hub\src\installer" $obj
    Copy-Item "$src\app\Jarvis.pyw" "$hub\src"
    Copy-Tree "$src\app\jarvis" "$obj\update"
    if (Test-Path "$hub\update.zip") { Remove-Item "$hub\update.zip" }
    [IO.Compression.ZipFile]::CreateFromDirectory("$obj\update", (Join-Path (Resolve-Path $hub) 'update.zip'), 'Optimal', $false)
    Remove-Item "$obj\update" -Recurse -Force
    [IO.File]::WriteAllText("$hub\version.txt", "$version $((Get-FileHash "$hub\update.zip" -Algorithm SHA256).Hash) $(Get-Constant BASE)")
    if ($Update) { "Обновление $version готово: $hub"; return }
}

Copy-Item "$src\Jarvis.exe", "$src\START.txt" $pay
New-Item -ItemType Directory "$pay\app" | Out-Null
Copy-Item "$src\app\Jarvis.pyw", "$src\app\jarvis.ico", "$src\app\jarvis.png" "$pay\app"
Copy-Tree "$src\app\jarvis" "$pay\app\jarvis"
Copy-Tree "$src\app\models\gigaam-v4" "$pay\app\models\gigaam-v4"
Copy-Tree "$src\app\runtime" "$pay\app\runtime" "$src\app\runtime\Lib\site-packages"
$keep = 'PySide6|shiboken6|pyside6|numpy|onnxruntime|onnx_asr|sounddevice|_sounddevice|cffi|_cffi_backend|pycparser|flatbuffers|protobuf|google|packaging|typing_extensions'
foreach ($item in Get-ChildItem "$src\app\runtime\Lib\site-packages" | Where-Object Name -match "^($keep)([-_.]|$)") {
    $to = "$pay\app\runtime\Lib\site-packages\$($item.Name)"
    if ($item.PSIsContainer) { Copy-Tree $item.FullName $to } else { New-Item -ItemType Directory -Force (Split-Path $to) | Out-Null; Copy-Item $item.FullName $to }
}
Build-Exe "$pay\Uninstall.exe" '/define:UNINSTALL'

# Не Compress-Archive: он пишет пути через «\» и медленнее.
if (Test-Path "$obj\payload.zip") { Remove-Item "$obj\payload.zip" }
[AppContext]::SetSwitch('Switch.System.IO.Compression.ZipFile.UseBackslash', $false)
[IO.Compression.ZipFile]::CreateFromDirectory($pay, "$obj\payload.zip", 'Optimal', $false)
Build-Exe $out "/resource:$obj\payload.zip,payload.zip"
Remove-Item $pay -Recurse -Force
Remove-Item "$obj\payload.zip"
Get-Item $out | ForEach-Object { '{0}  {1:N0} МБ' -f $_.FullName, ($_.Length / 1MB) }
