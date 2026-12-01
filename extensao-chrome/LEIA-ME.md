# Extensão do Chrome — Automatic Study System

Lê a página aberta (ou só o trecho que você selecionou, ou uma captura de tela) e mostra as respostas num **painel lateral**, usando o seu Automatic Study System (versão site ou a do seu computador). Funciona no Chrome, Edge, Brave e outros baseados em Chromium (versão 116 ou mais nova).

## Instalar (sem loja, ~1 minuto)
1. Extraia `extensao-chrome.zip` numa pasta que você **não vai apagar**.
2. No Chrome abra `chrome://extensions` e ligue **Modo do desenvolvedor** (canto superior direito).
3. Clique em **Carregar sem compactação** e escolha a pasta extraída.
4. Clique no ícone de quebra-cabeça e **fixe** a extensão.

## Conectar (uma vez)
1. No Automatic Study System (site ou programa): **⚙ Configurações de IA → Extensão do Chrome → Gerar token da extensão** e copie o token.
2. Clique no ícone da extensão → cole o **endereço** do Automatic Study System (ex.: `https://atividades.seusite.com.br` ou `http://127.0.0.1:5055`) e o **token** → *Salvar e testar conexão*. O Chrome vai pedir permissão para falar com esse endereço: clique em **Permitir**.

## Usar
1. Abra a página com as questões e **clique no ícone da extensão** (abre o painel e dá acesso àquela aba).
2. *(Opcional)* selecione só o trecho desejado. Para imagens/gráficos/páginas digitalizadas, marque **Usar captura de tela** (exige IA que leia imagens).
3. **Ler esta página e responder** → confira a prévia e **quem vai receber o conteúdo** → **Autorizar e responder**.
4. As respostas aparecem no painel, com confiança, avisos de dúvida e botão **Copiar**. Por padrão o documento é **apagado do servidor** logo depois.

## Segurança e privacidade
- Nada é enviado sem o seu clique em **Autorizar e responder**, e a tela mostra o que vai ser enviado e para qual IA.
- A extensão só acessa a aba onde você clicou no ícone (`activeTab`) e o endereço do seu Automatic Study System. A opção “Permitir em todos os sites” é opcional e só aparece se o Chrome bloquear o acesso.
- O token fica guardado só neste navegador; você pode **revogá-lo** a qualquer momento no site. Gerar outro invalida o anterior.
- A extensão **não clica nem preenche respostas na página**: só mostra as respostas para você. Verifique as regras da sua escola/plataforma sobre o uso de IA em atividades e provas.

## Limites
- Não lê páginas internas do Chrome (`chrome://`), a Chrome Web Store, nem o conteúdo de PDFs abertos no visualizador do Chrome (para PDF, envie o arquivo pelo site).
- Questões que aparecem só como imagem exigem “captura de tela” e uma IA com visão; a captura pega só a parte visível da página.
- Distribuição pela Chrome Web Store não foi feita (exige conta de desenvolvedor e revisão do Google); a instalação é “sem compactação”.
