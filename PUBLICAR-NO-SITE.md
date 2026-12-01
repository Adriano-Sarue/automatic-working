# Publicar como site (SaaS) — sem ninguém precisar baixar nada

O mesmo sistema roda como **site com contas de usuário**: seus usuários entram pelo navegador (computador ou celular), criam conta, enviam o arquivo e baixam o resultado. Cada conta só enxerga os próprios documentos.

> Eu (o assistente) não tenho acesso a nenhum servidor seu e **não publiquei o site**. Abaixo está tudo pronto para você (ou quem cuida do seu servidor) publicar em ~15 minutos.

## O que você precisa
1. Um lugar para hospedar com **disco persistente** (para guardar contas e documentos). 
2. (Opcional, mas recomendado) um **domínio** próprio, ex.: `atividades.seusite.com.br`.
3. Uma chave gratuita de IA do **operador** (Groq ou Gemini) para oferecer aos usuários — ou deixe cada usuário colocar a própria chave.

## Opção A — Render.com (mais fácil, sem servidor para administrar)
1. Coloque este projeto num repositório do GitHub (já está em `Adriano-Sarue/automatic-working`).
2. No Render: **New → Blueprint** → escolha o repositório. Ele lê o `render.yaml` automaticamente.
3. Preencha `GROQ_API_KEY` e/ou `GEMINI_API_KEY` (opcional). O `SECRET_KEY` é gerado sozinho.
4. Aguarde o build. O endereço `https://….onrender.com` já funciona com HTTPS. Domínio próprio: *Settings → Custom Domains*.
> O **disco persistente exige plano pago** do Render (o plano gratuito apaga os dados a cada reinício).
> Em outra nuvem (Railway, Fly.io, etc.) vale o mesmo: usar o `Dockerfile`, montar um volume em `/data` e definir as variáveis do `.env.example`.

## Opção B — Servidor próprio (VPS) com HTTPS automático
Num servidor Linux com Docker (ex.: VPS de R$ 25–40/mês):
```
git clone https://github.com/Adriano-Sarue/automatic-working.git && cd automatic-working
git checkout claude/ai-exercise-solver-system-4gmnoa
cp .env.example .env        # edite: DOMINIO e SECRET_KEY (obrigatórios)
docker compose up -d --build
```
Aponte o DNS do domínio (registro **A**) para o IP do servidor. O Caddy emite o certificado HTTPS sozinho.

## Variáveis principais (`.env.example`)
| Variável | Para que serve |
|---|---|
| `SECRET_KEY` | **Obrigatória.** Protege sessões e criptografa as chaves de API dos usuários. Guarde-a: se mudar, os usuários precisam recadastrar as chaves. |
| `DOMINIO` / `ALLOWED_HOSTS` | Só responde nesse domínio. |
| `INVITE_CODE` | Só cria conta quem souber o código (ótimo para escola/turma). |
| `ALLOW_SIGNUP=0` | Fecha novos cadastros. |
| `GROQ_API_KEY`, `GEMINI_API_KEY`, `OPENROUTER_API_KEY` | Chaves **compartilhadas e gratuitas** do operador. Chaves de serviços **pagos** (Claude, ChatGPT, DeepSeek) **nunca** são compartilhadas — o usuário usa a própria, se quiser. |
| `MAX_REQUESTS_PER_DAY`, `MAX_REQUESTS_PER_DOC`, `MAX_DOCS_PER_USER`, `MAX_UPLOAD_MB` | Tetos **por usuário** (o usuário não consegue ultrapassar). |

## O que muda em relação à versão para computador
- **Login obrigatório**; senhas guardadas com hash forte; bloqueio após 6 tentativas erradas; botão **Excluir conta** (apaga tudo do usuário).
- Cada usuário tem pasta, configurações, chaves e consumo **separados**. Chaves ficam **criptografadas** no disco.
- O **modelo local (Ollama)** e **URLs personalizadas** ficam desativados (evitam que usuários façam o servidor acessar a rede interna).
- Cookies seguros, HTTPS forçado (HSTS), proteção contra CSRF/clickjacking, só aceita o seu domínio.
- Documentos apagados automaticamente após 7 dias (padrão, cada usuário ajusta).

## Pontos de atenção (leia antes de abrir ao público)
1. **Quem paga a IA?** Duas opções: (a) cada usuário cola a **própria chave** (custo zero para você); (b) você oferece chave gratuita compartilhada — as cotas gratuitas da Groq/Gemini são **divididas entre todos os usuários** e podem acabar rápido.
2. **Privacidade/LGPD:** você passa a guardar documentos e e-mails de terceiros e a enviá-los a provedores de IA (EUA etc.) mediante autorização do usuário. Publique **Política de Privacidade e Termos de Uso** e avise isso. Se atender menores de idade, atenção redobrada.
3. **Licença do PyMuPDF (AGPL):** a biblioteca de PDF usada é AGPL. Oferecer o sistema como site exige disponibilizar o código-fonte aos usuários (ou adquirir licença comercial da Artifex). Consulte um advogado antes de comercializar.
4. **Escala:** roda **1 processo com várias threads** (as tarefas de fundo ficam na memória). Atende bem dezenas de usuários simultâneos; para centenas é preciso reescrever com fila (Redis/Celery) e banco de dados.
5. **Sem recuperação de senha por e-mail** (não há envio de e-mail configurado): o usuário que esquecer a senha precisa de uma conta nova (ou você apaga/ajusta manualmente).
6. **Backups:** faça backup periódico do volume `/data`.
7. **Uso indevido:** o sistema resolve atividades; decida sua política sobre uso acadêmico e avise os usuários de que as respostas podem conter erros.

## O que foi testado
- 47 testes automáticos (13 deles do modo site): login/cadastro/logout, bloqueio de força bruta, **isolamento entre usuários**, chaves criptografadas em disco, bloqueio de SSRF/local, tetos de consumo, convite, domínio permitido, CSRF, cotas, exclusão de conta, tarefas de fundo com o usuário correto.
- Navegador real (Chromium) contra **gunicorn** em modo site: criar conta, configurar IA compartilhada, enviar, autorizar, responder, baixar, sair, outra conta sem ver o documento, senha errada.
- **Não testado:** build da imagem **Docker**, `docker compose`/Caddy e o `render.yaml` (o Docker daemon não roda no ambiente onde desenvolvi); HTTPS real; carga com muitos usuários; IAs reais (igual à versão local).
