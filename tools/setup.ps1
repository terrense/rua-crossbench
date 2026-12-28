# Windows PowerShell 5.1 or PowerShell 7. Dot-source in a dedicated shell:
#   . .\tools\setup.ps1
#   . .\tools\setup.ps1 -Work D:\libero-fresh -Python D:\anaconda\envs\feng\python.exe -Install
#   & $Python -B ...
# -Install needs Git, internet and the base packages in requirements-windows.txt.
# A failed install is left intact. Choose a different fresh directory for retries.
[CmdletBinding()]
param(
    [string]$Work = 'D:\CodexBench\2026-12-26\new-chat\work\libero_eval',
    [string]$Python = 'D:\anaconda\envs\feng\python.exe',
    [switch]$Install
)

$Work = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($Work)
$Python = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($Python)

# Keep helpers and error preferences local while exporting process environment variables.
& {
    param($Repo)
    $ErrorActionPreference = 'Stop'
    $revision = '8f1084e3132a39270c3a13ebe37270a43ece2a01'
    $requirements = Join-Path $Repo 'requirements-windows.txt'
    $source = Join-Path $Work 'src\LIBERO'
    $lib = Join-Path $Work 'lib'
    $config = Join-Path $Work 'config\config.yaml'
    $macros = Join-Path $lib 'robosuite\macros.py'
    $dll = Join-Path $lib 'robosuite\utils\mujoco.dll'

    if (-not (Test-Path -LiteralPath $Python -PathType Leaf)) {
        throw "Missing base Python executable: $Python"
    }
    if ($Install) {
        if ((Test-Path -LiteralPath $Work) -and
            ((-not (Test-Path -LiteralPath $Work -PathType Container)) -or
             (Get-ChildItem -LiteralPath $Work -Force | Select-Object -First 1))) {
            throw "Install requires a new or empty -Work directory. Nothing changed in $Work"
        }
        if (-not (Test-Path -LiteralPath $requirements -PathType Leaf)) {
            throw "Missing $requirements"
        }
        $null = Get-Command git -CommandType Application -ErrorAction Stop
    } else {
        foreach ($file in @((Join-Path $source 'libero\libero\__init__.py'), $macros, $dll, $config)) {
            if (-not (Test-Path -LiteralPath $file -PathType Leaf)) {
                throw "Missing $file. Use -Install only with a fresh -Work directory."
            }
        }
    }

    $env:TEMP = Join-Path $Work 'tmp'
    $env:TMP = $env:TEMP
    $env:TMPDIR = $env:TEMP
    $env:LIBERO_CONFIG_PATH = Join-Path $Work 'config'
    $env:PYTHONPATH = "$source;$lib;$Repo"
    $env:HOME = Join-Path $Work 'home'
    $env:USERPROFILE = $env:HOME
    $env:MPLCONFIGDIR = Join-Path $Work 'cache\mpl'
    $env:TORCH_HOME = Join-Path $Work 'cache\torch'
    $env:NUMBA_CACHE_DIR = Join-Path $Work 'cache\numba'
    $env:PIP_CACHE_DIR = Join-Path $Work 'cache'
    $env:MUJOCO_GL = 'glfw'
    $env:PYTHONDONTWRITEBYTECODE = '1'
    $env:PYTHONIOENCODING = 'utf-8'
    $env:OMP_NUM_THREADS = '1'
    $env:OPENBLAS_NUM_THREADS = '1'
    if (-not $Install) { return }

    foreach ($folder in 'src','tmp','config','home','datasets','cache\mpl','cache\torch','cache\numba') {
        $null = [IO.Directory]::CreateDirectory((Join-Path $Work $folder))
    }
    & git clone --no-checkout https://github.com/Lifelong-Robot-Learning/LIBERO.git $source
    if ($LASTEXITCODE -ne 0) { throw 'LIBERO clone failed' }
    & git -C $source checkout --detach $revision
    if ($LASTEXITCODE -ne 0) { throw 'LIBERO checkout failed' }

    if (Test-Path -LiteralPath $lib) { throw "Refusing to modify existing $lib" }
    & $Python -I -B -m pip install --target $lib --no-deps --no-compile --disable-pip-version-check -r $requirements
    if ($LASTEXITCODE -ne 0) { throw 'Dependency installation failed' }

    # Patch this fresh Windows target only. Do not touch the base interpreter.
    [IO.File]::Copy((Join-Path $lib 'mujoco\mujoco.dll'), $dll, $false)
    $utf8 = [Text.UTF8Encoding]::new($false)
    $content = [IO.File]::ReadAllText($macros)
    $settings = @{ MUJOCO_GPU_RENDERING = 'False'; FILE_LOGGING_LEVEL = 'None' }
    foreach ($name in $settings.Keys) {
        $pattern = "(?m)^$name[ \t]*=[^\r\n]*"
        if ([regex]::Matches($content, $pattern).Count -ne 1) {
            throw "Unexpected robosuite macro: $name"
        }
        $content = [regex]::Replace($content, $pattern, "$name = " + $settings[$name])
    }
    [IO.File]::WriteAllText($macros, $content, $utf8)

    # JSON is valid YAML. Preconfigure absolute paths to avoid the first-import prompt.
    $root = (Join-Path $source 'libero\libero').Replace('\','/')
    $paths = [ordered]@{
        benchmark_root = $root
        assets = "$root/assets"
        bddl_files = "$root/bddl_files"
        init_states = "$root/init_files"
        datasets = (Join-Path $Work 'datasets').Replace('\','/')
    }
    if (Test-Path -LiteralPath $config) { throw "Refusing to overwrite $config" }
    [IO.File]::WriteAllText($config, ($paths | ConvertTo-Json), $utf8)
} (Split-Path -Parent $PSScriptRoot)
