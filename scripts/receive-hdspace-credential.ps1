param(
  [int]$Port = 19698,
  [string]$OutputPath = 'C:\MediaServer\secrets\hdspace\credential.json'
)

$ErrorActionPreference = 'Stop'
$listener = [System.Net.HttpListener]::new()
$listener.Prefixes.Add("http://127.0.0.1:$Port/")
$listener.Start()

function Send-Page($response, [string]$body, [int]$status = 200) {
  $bytes = [Text.Encoding]::UTF8.GetBytes($body)
  $response.StatusCode = $status
  $response.ContentType = 'text/html; charset=utf-8'
  $response.Headers['Cache-Control'] = 'no-store'
  $response.Headers['Pragma'] = 'no-cache'
  $response.ContentLength64 = $bytes.Length
  $response.OutputStream.Write($bytes, 0, $bytes.Length)
  $response.Close()
}

$form = @'
<!doctype html><html><head><meta name="viewport" content="width=device-width,initial-scale=1">
<title>HD-Space credential</title><style>body{font:16px system-ui;background:#101214;color:#eee;max-width:30rem;margin:3rem auto;padding:1rem}label{display:block;margin:1rem 0 .35rem}input,button{box-sizing:border-box;width:100%;padding:.85rem;border-radius:.5rem;border:1px solid #555;background:#191c20;color:#fff}button{margin-top:1.25rem;background:#0a7;color:#fff;border:0;font-weight:700}.note{color:#aaa;font-size:.9rem}</style></head>
<body><h1>HD-Space sign-in</h1><p class="note">Tailnet-only, HTTPS protected. The password is DPAPI encrypted on this PC and is never logged.</p>
<form method="post" autocomplete="off"><label for="username">Username</label><input id="username" name="username" required autocomplete="username">
<label for="password">Password</label><input id="password" name="password" type="password" required autocomplete="current-password">
<button type="submit">Send securely</button></form></body></html>
'@

try {
  while ($listener.IsListening) {
    $context = $listener.GetContext()
    if ($context.Request.HttpMethod -eq 'GET') { Send-Page $context.Response $form; continue }
    if ($context.Request.HttpMethod -ne 'POST') { Send-Page $context.Response '<h1>Method not allowed</h1>' 405; continue }

    $reader = [IO.StreamReader]::new($context.Request.InputStream, $context.Request.ContentEncoding)
    $pairs = @{}
    foreach ($part in ($reader.ReadToEnd() -split '&')) {
      $kv = $part -split '=', 2
      if ($kv.Count -eq 2) { $pairs[[Uri]::UnescapeDataString($kv[0])] = [Uri]::UnescapeDataString(($kv[1] -replace '\+', ' ')) }
    }
    if ([string]::IsNullOrWhiteSpace($pairs.username) -or [string]::IsNullOrWhiteSpace($pairs.password)) {
      Send-Page $context.Response '<h1>Missing username or password</h1>' 400; continue
    }

    $parent = Split-Path -Parent $OutputPath
    New-Item -ItemType Directory -Path $parent -Force | Out-Null
    $secure = ConvertTo-SecureString $pairs.password -AsPlainText -Force
    [pscustomobject]@{ username = $pairs.username; protectedPassword = ConvertFrom-SecureString $secure; createdAt = (Get-Date).ToString('o') } |
      ConvertTo-Json | Set-Content -LiteralPath $OutputPath -Encoding utf8
    & icacls.exe $parent /inheritance:r /grant:r "$env:USERNAME`:(OI)(CI)F" | Out-Null
    $pairs.Clear(); $secure = $null
    Send-Page $context.Response '<!doctype html><meta name="viewport" content="width=device-width"><body style="font:18px system-ui;background:#101214;color:#eee;padding:2rem"><h1>Credential received</h1><p>You can close this page.</p></body>'
  }
} finally {
  $listener.Stop()
}
