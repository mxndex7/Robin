# Robin

Assistente pessoal para Windows com ChatGPT e Gemini. Guarde ideias com a captura rápida, organize notas e tarefas na memória e retome projetos com o contexto que você salvou.

## Instalar no Windows

Quando houver uma versão publicada, baixe **Robin-x64.msi** em **Assets** e execute o instalador. Ele é para Windows 10 e 11 de 64 bits e cria um atalho no menu Iniciar. Se o Windows pedir o WebView2 Runtime, instale-o e abra o MSI novamente. [Releases do Robin](https://github.com/mxndex7/Robin/releases) · [WebView2 Runtime](https://developer.microsoft.com/microsoft-edge/webview2/)

### Pelo PowerShell

Cole o bloco inteiro em uma janela do PowerShell. Ele busca o MSI da última release, verifica o SHA-256 e abre o instalador.

```powershell
& {
    $ErrorActionPreference = 'Stop'
    try {
        $release = Invoke-RestMethod -UseBasicParsing 'https://api.github.com/repos/mxndex7/Robin/releases/latest'
    } catch {
        if ([int]$_.Exception.Response.StatusCode -eq 404) {
            throw 'O instalador ainda não foi publicado. Consulte github.com/mxndex7/Robin/releases.'
        }
        throw
    }
    $asset = $release.assets | Where-Object name -EQ 'Robin-x64.msi' | Select-Object -First 1
    if (!$asset -or $asset.digest -notmatch '^sha256:[0-9a-f]{64}$' -or
        $asset.browser_download_url -notlike 'https://github.com/mxndex7/Robin/releases/download/*/Robin-x64.msi') {
        throw 'O MSI oficial com SHA-256 ainda não está disponível nessa release.'
    }
    $file = Join-Path ([IO.Path]::GetTempPath()) ('Robin-' + [guid]::NewGuid().ToString('N') + '.msi')
    try {
        Invoke-WebRequest -UseBasicParsing -Uri $asset.browser_download_url -OutFile $file
        if ((Get-FileHash -LiteralPath $file -Algorithm SHA256).Hash -ne $asset.digest.Substring(7)) {
            throw 'O arquivo baixado não passou na verificação de integridade.'
        }
        $installer = Join-Path $env:SystemRoot 'System32\msiexec.exe'
        $setup = Start-Process $installer -ArgumentList '/i', ('"' + $file + '"'), '/norestart' -PassThru -Wait
        if ($setup.ExitCode -notin 0, 1602, 3010) { throw "O Windows Installer retornou o código $($setup.ExitCode)." }
    } finally {
        Remove-Item -LiteralPath $file -ErrorAction SilentlyContinue
    }
}
```

## Primeiro uso

- **Conectar ChatGPT** abre a opção **Entrar com o ChatGPT**. Autorize o Robin no navegador com uma conta elegível e volte ao aplicativo. [Uso do plano ChatGPT em outros apps](https://help.openai.com/pt-br/articles/20001542-using-your-chatgpt-plan-in-other-apps-and-sites)
- **Configurar Gemini** abre o campo para colar e validar sua chave. [Criar uma chave no Google AI Studio](https://aistudio.google.com/apikey)
- **Explorar sem conectar** abre as **Capturas rápidas**. Você pode configurar um provedor mais tarde pela tela inicial ou pelas **Configurações**.

Você pode conectar os dois provedores e escolher qual usar em novas conversas. As conversas existentes mantêm o provedor original. O Robin guarda o próprio histórico, separado do histórico do ChatGPT e do Gemini.

## No dia a dia

| Recurso | Como usar |
| --- | --- |
| **Captura rápida** | Pressione `Ctrl+Alt+N`, mesmo com o Robin na bandeja. Digite e pressione **Enter** para salvar ou **Esc** para cancelar. A tela inicial mostra quantas capturas estão pendentes. Use o cartão ou **Revisar capturas** em **Comandos** para abrir a lista. |
| **Memória e núcleo** | Peça ao Robin para lembrar de algo e revise as notas e tarefas na aba **Memória**. Edite o campo **Nome** em **Núcleo** para personalizar a saudação da tela inicial. |
| **Pontos de retomada** | Peça “Robin, guarda onde a gente parou” ou abra **Retomar um projeto** em **Comandos**. O cartão da tela inicial abre o ponto mais recente quando houver um salvo. Use **Usar no chat** para revisar o contexto antes de enviar. |
| **Conferir mudanças** | Escolha uma pasta no chat e use **Acompanhar arquivos** em um ponto salvo. Mais tarde, escolha a mesma pasta e clique em **Conferir mudanças**. A comparação roda no PC. |
| **Arquivos e pastas** | Use o clipe para anexar até quatro arquivos de texto (32 KB por arquivo e 64 KB no total). Use o ícone de pasta para permitir que o provedor consulte trechos em uma pasta selecionada, em modo somente leitura. |
| **Atalhos** | `Ctrl+Alt+R` mostra ou esconde o Robin, `Ctrl+K` abre os comandos e `Ctrl+L` inicia uma conversa. O **X** esconde o Robin na bandeja. Use **Sair** no menu da bandeja para encerrar. |

Enquanto o chat usa uma pasta ou anexos, as ações de memória pelo chat ficam suspensas. Abra outra conversa para pedir que o Robin guarde algo.

## Dados e privacidade

- **No PC.** O núcleo, a memória, as conversas, as capturas e os pontos de retomada ficam em `%APPDATA%\Robin`. Use **Configurações → Abrir pasta** para encontrar seus dados. As chaves do Gemini e do Supabase ficam em `credenciais.bin`, protegidas pelo Windows (DPAPI) e legíveis só pela sua conta neste PC. Mantenha essa pasta privada.
- **Chaves ao atualizar ou trocar de PC.** Ao abrir esta versão, o Robin move as chaves que estavam em texto puro no `.env` para `credenciais.bin`, sem pedir que você as digite de novo. Depois disso, versões anteriores do Robin não encontram as chaves e pedem para configurá-las. Ao copiar a pasta de dados para outro usuário do Windows ou outro computador, configure as chaves novamente nas **Configurações**.
- **No provedor.** Ao conversar, o provedor ativo recebe a mensagem e o contexto relevante, como o núcleo, trechos da memória e mensagens recentes. Também recebe os anexos enviados e os trechos que consulta da pasta selecionada. Respostas que citem esses trechos ficam no histórico. Com o Gemini, a busca por significado também pode enviar texto para calcular embeddings. [Termos da Gemini API](https://ai.google.dev/gemini-api/terms)
- **Entre PCs.** O Supabase é opcional e sincroniza a memória e as conversas do Gemini no seu próprio projeto. As conversas do ChatGPT, as capturas e os pontos de retomada ficam no PC.

### Backup e restauração

Em **Configurações → Backup e restauração**, use **Exportar backup** para salvar conversas, memória, núcleo, capturas e pontos de retomada em um arquivo `.robin-backup.zip`. O ZIP contém dados pessoais em texto legível. Guarde-o em local privado.

No PC de destino, abra **Restaurar backup**, confira a prévia e escolha quais versões usar nos conflitos. O padrão é manter a versão deste PC e acrescentar os itens que faltam. Clique em **Restaurar ao reabrir**, feche o Robin com **Sair** na bandeja e abra-o novamente. O Robin guarda uma cópia dos dados anteriores na pasta `.robin-backups`.

Com Supabase, a exportação usa a cópia que está no PC. Restaure com o Supabase desconectado no destino. Ao reconectar um projeto já usado neste PC, a sincronização pode substituir ou remover dados locais restaurados para refletir o conteúdo da nuvem.

Reconecte ChatGPT ou Gemini para conversar. O histórico do ChatGPT pode ser consultado no destino. O envio na mesma conversa depende de o perfil original continuar disponível.

### Configurar o Supabase

1. Crie um projeto dedicado ao Robin no Supabase.
2. No **SQL Editor**, rode primeiro [supabase_memorias.sql](scripts/supabase_memorias.sql) e depois [supabase_conversas.sql](scripts/supabase_conversas.sql).
3. Em **Configurações → Memória na nuvem**, cole a URL do projeto e uma chave secreta `sb_secret_...` e clique em **Conectar**. Essa chave tem acesso amplo ao projeto. Guarde-a em privado.

Na primeira conexão, as notas e tarefas locais são enviadas ao projeto. Se já houver um núcleo na nuvem, ele passa a ser usado e a cópia local é preservada. Apagar uma conversa sincronizada também a remove dos outros PCs.

Para sincronizar apenas o núcleo pelo Git, use um repositório privado na própria pasta de dados e habilite **Sincronizar memória com Git** em Configurações. O Robin faz commit só do `memory.md` ao salvar e envia ao branch remoto configurado; só envia commits que ele mesmo criou e registrou neste repositório. Se houver outros commits locais ainda não enviados (inclusive os de versões anteriores do Robin), se o branch não tiver upstream ou se o repositório mudar durante o envio, o commit fica no PC e o envio é suspenso com um aviso; nesse caso, envie com `git push` depois de conferir o histórico.

## Rodar pelo código-fonte

No Windows com Python 3.13 e WebView2, abra o PowerShell na pasta do projeto.

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements-dev.txt
.\.venv\Scripts\python app.py
```

Use `--replace` para trocar uma instância em execução pela versão atual. Para testar sem conectar um provedor, defina `$env:ROBIN_MOCK = '1'` antes de rodar. A simulação usa uma pasta de dados separada e mantém o chat ativo com respostas simuladas.

### Desenvolver e empacotar

```powershell
.\.venv\Scripts\python -m pytest
.\.venv\Scripts\python scripts\serve_ui.py
```

Para testar somente a interface, abra `http://127.0.0.1:5180/index.html?mock`. Acrescente `&key` para simular um provedor conectado.

- **Executável.** Rode `.\scripts\build.bat`. A saída fica em `dist\Robin\`. Para copiar o app para outro PC, leve a pasta inteira.
- **Instalador.** Com Git e o SDK do .NET disponíveis, rode `.\scripts\build-installer.ps1`. O script usa os recursos da interface rastreados pelo Git e gera `dist\instalador\Robin-x64.msi`.

Criado por [mxndex7](https://github.com/mxndex7).
