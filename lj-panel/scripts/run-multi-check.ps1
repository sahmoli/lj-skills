param(
    [Parameter(Mandatory = $false)]
    [string]$Prompt = "",

    [Parameter(Mandatory = $false)]
    [string]$PromptFile = "",

    [Parameter(Mandatory = $false)]
    [string[]]$AttachFiles = @(),

    [Parameter(Mandatory = $false)]
    [int]$TimeoutSec = 300,

    [Parameter(Mandatory = $false)]
    [string]$GrokModel = "grok-4.7",

    [Parameter(Mandatory = $false)]
    [string]$GrokEffort = "",

    [Parameter(Mandatory = $false)]
    [string]$BotName = "",

    [Parameter(Mandatory = $false)]
    [string]$GrokMode = "",

    [Parameter(Mandatory = $false)]
    [string]$OpusModel = "",

    [Parameter(Mandatory = $false)]
    [string]$OpusEffort = "",

    [switch]$IncludeOpus,

    [switch]$SkipOpus,

    [Parameter(Mandatory = $false)]
    [string]$CodexModel = "gpt-6.2-sol",

    [Parameter(Mandatory = $false)]
    [string]$CodexEffort = "medium",

    [Parameter(Mandatory = $false)]
    [string]$Cwd = "",

    [Parameter(Mandatory = $false)]
    [string]$GoModels = "",

    [switch]$AllowExpensiveGo,

    [switch]$DeepSeekPro,

    [switch]$SkipOpenCodeGo,

    [switch]$SkipGrok,

    [switch]$SkipCodex,

    [switch]$WebSearch,

    [switch]$UseUserConfig,

    [switch]$NoConcise,

    [switch]$PersistSession,

    [switch]$Help
)

$ErrorActionPreference = "Continue"
$utf8NoBom = [System.Text.UTF8Encoding]::new($false)
[Console]::InputEncoding = $utf8NoBom
[Console]::OutputEncoding = $utf8NoBom
$OutputEncoding = $utf8NoBom

$runnerScript = Join-Path $PSScriptRoot "run-multi-check.mjs"
$nodeArgs = @($runnerScript)

if ($Help) {
    $nodeArgs += "--help"
} else {
    if (-not [string]::IsNullOrWhiteSpace($Prompt)) {
        $nodeArgs += @("--prompt", $Prompt)
    }
    if (-not [string]::IsNullOrWhiteSpace($PromptFile)) {
        $nodeArgs += @("--prompt-file", $PromptFile)
    }
    foreach ($f in $AttachFiles) {
        if (-not [string]::IsNullOrWhiteSpace($f)) {
            $nodeArgs += @("--file", $f)
        }
    }
    $nodeArgs += @("--timeout", "$TimeoutSec", "--grok-model", $GrokModel)
    if (-not [string]::IsNullOrWhiteSpace($GrokEffort)) {
        $nodeArgs += @("--grok-effort", $GrokEffort)
    }
    if (-not [string]::IsNullOrWhiteSpace($BotName)) {
        $nodeArgs += @("--bot", $BotName)
    }
    if (-not [string]::IsNullOrWhiteSpace($GrokMode)) {
        $nodeArgs += @("--grok-mode", $GrokMode)
    }
    if ($IncludeOpus) {
        $nodeArgs += "--include-opus"
    }
    if (-not [string]::IsNullOrWhiteSpace($OpusModel)) {
        $nodeArgs += @("--opus-model", $OpusModel)
    }
    if (-not [string]::IsNullOrWhiteSpace($OpusEffort)) {
        $nodeArgs += @("--opus-effort", $OpusEffort)
    }
    if ($SkipOpus) {
        $nodeArgs += "--skip-opus"
    }
    if (-not [string]::IsNullOrWhiteSpace($CodexModel)) {
        $nodeArgs += @("--codex-model", $CodexModel)
    }
    if (-not [string]::IsNullOrWhiteSpace($CodexEffort)) {
        $nodeArgs += @("--codex-effort", $CodexEffort)
    }
    if (-not [string]::IsNullOrWhiteSpace($Cwd)) {
        $nodeArgs += @("--cwd", $Cwd)
    }
    if (-not [string]::IsNullOrWhiteSpace($GoModels)) {
        $nodeArgs += @("--go-models", $GoModels)
    }
    if ($AllowExpensiveGo) {
        $nodeArgs += "--allow-expensive-go"
    }
    if ($DeepSeekPro) {
        $nodeArgs += "--deepseek-pro"
    }
    if ($SkipOpenCodeGo) {
        $nodeArgs += "--skip-opencode-go"
    }
    if ($SkipGrok) {
        $nodeArgs += "--skip-grok"
    }
    if ($SkipCodex) {
        $nodeArgs += "--skip-codex"
    }
    if ($WebSearch) {
        $nodeArgs += "--web-search"
    }
    if ($UseUserConfig) {
        $nodeArgs += "--use-user-config"
    }
    if ($NoConcise) {
        $nodeArgs += "--no-concise"
    }
    if ($PersistSession) {
        $nodeArgs += "--persist-session"
    }
}

& node @nodeArgs
exit $LASTEXITCODE
