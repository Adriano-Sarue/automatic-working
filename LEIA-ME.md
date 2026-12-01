# Automatic Study System

> **Quer usar como site, sem instalar nada nos computadores dos usuários?** Veja **[PUBLICAR-NO-SITE.md](PUBLICAR-NO-SITE.md)**.
>
> **Prefere usar direto na página das atividades?** Há uma **extensão do Chrome**: veja [extensao-chrome/LEIA-ME.md](extensao-chrome/LEIA-ME.md).

Você anexa um arquivo com questões (PDF, Word, TXT, foto ou print), escolhe o estilo das respostas e recebe o **documento de volta, respondido** — com a alternativa correta destacada nas questões objetivas.

Tudo roda **no seu computador**. Só o conteúdo do arquivo vai para a IA que você escolher — e somente depois que você autorizar, a cada documento.

---

## 1. Instalação (3 passos, só na primeira vez)

### Passo 1 — Ter o Python instalado
- **Windows:** baixe em <https://www.python.org/downloads/> e instale **marcando a caixa “Add python.exe to PATH”**.
  (Se o Python não estiver instalado, o próprio `INICIAR.bat` abre essa página para você.)
- **Mac:** baixe em <https://www.python.org/downloads/>.
- **Linux (Ubuntu/Debian):** `sudo apt install python3 python3-venv python3-pip`

Precisa ser Python 3.9 ou mais novo.

### Passo 2 — Extrair o ZIP
Clique com o botão direito em `Automatic-Study-System.zip` → **Extrair tudo**. Escolha uma pasta fácil (ex.: Documentos).

### Passo 3 — Iniciar
| Sistema | O que fazer |
|---|---|
| Windows | Dois cliques em **`INICIAR.bat`** |
| Mac | Dois cliques em **`Iniciar.command`** (se o Mac bloquear: botão direito → Abrir) |
| Linux | No terminal da pasta: `./iniciar.sh` |

Na **primeira vez** o programa baixa sozinho as bibliotecas (1 a 3 minutos, precisa de internet). Nas próximas vezes abre em segundos. O navegador abre sozinho em `http://127.0.0.1:5055`.

**Para encerrar:** feche a janela preta do programa.

---

## 2. Configurar uma IA (obrigatório, uma vez)

Clique em **⚙ Configurações de IA**. Escolha pelo menos uma opção. **Comece pelas gratuitas:**

| Opção | Custo | Como conseguir a chave |
|---|---|---|
| **Groq** | Gratuito (com limites diários) | Crie conta em <https://console.groq.com/keys> → *Create API Key* → cole no programa. |
| **Gemini (Google)** | Gratuito (com limites) — lê imagens/digitalizados | <https://aistudio.google.com/apikey> → *Create API key*. |
| **OpenRouter** | Modelos terminados em `:free` são gratuitos | <https://openrouter.ai/keys>. |
| **Modelo local** | Gratuito, 100% no seu PC | Instale o Ollama (<https://ollama.com/download>), rode `ollama pull llama3.1` e habilite “Modelo local”. Sem chave. |
| Claude, ChatGPT, DeepSeek | **PAGOS** | Ficam **bloqueados** até você marcar “Permitir serviços PAGOS”. |

Depois: cole a chave → **Testar conexão** → marque **Habilitada** → escolha o **Provedor principal** → **Salvar**.

- **Fallback automático:** se a IA principal der erro ou ficar indisponível, o programa tenta a próxima da lista (use ↑ ↓ para mudar a ordem).
- **Listar modelos:** busca no próprio provedor os modelos que existem hoje (os nomes sugeridos podem ficar desatualizados com o tempo — se um modelo der erro “não encontrado”, use este botão).
- **Documentos com imagens, prints e digitalizados** exigem uma IA que **leia imagens** (Gemini, Claude, ChatGPT, Groq com modelo `llama-4`, ou local com visão). Se a IA escolhida não lê imagens, o programa avisa em vez de inventar.

---

## 3. Usando

1. **Anexar arquivo** — clique, arraste para a tela ou cole um print (Ctrl+V).
2. **Autorize o envio** — aparece quais IAs receberão o documento, se são pagas e uma estimativa de chamadas. Marque a caixa e continue. (Também existe “Detectar sem IA”, que não envia nada, mas só acha questões bem numeradas em arquivos de texto.)
3. O programa **identifica as questões**. Confira à direita: pode corrigir enunciados em *Editar resposta*.
4. **🎛 Personalizar respostas** — curtas / médias / longas / personalizadas (você escreve), linguagem natural ou formal, somente alternativas, passo a passo, nível de escolaridade, linhas por resposta, detalhamento, estilo, idioma, com ou sem explicações. Para uma questão específica, use o campo **“Instrução para esta questão”** no cartão dela.
5. **▶ Responder tudo** — acompanhe a barra de progresso. **⏸ Pausar** e retomar quando quiser (a questão em andamento termina antes de pausar).
6. **🔍 Revisar respostas** — uma segunda passada confere tudo; respostas que o revisor contesta são refeitas.
7. Em cada questão: **✎ Editar resposta**, **↻ Refazer questão** e **⚖ Segunda análise** (outra IA, se houver, resolve de forma independente e compara).
8. **⬇ Baixar arquivo completo** — “mesmo formato do original”, PDF, Word ou TXT.

### Como as respostas entram no arquivo
- **Word (DOCX):** as respostas são inseridas dentro do próprio documento, logo abaixo de cada questão (ou nas linhas `_____` reservadas); a alternativa correta fica destacada em verde.
- **TXT:** a resposta aparece logo após cada questão.
- **PDF:** a alternativa correta é destacada na página original e a resposta é escrita no espaço livre abaixo da questão. Se não houver espaço, ela vai para uma **página de complemento** logo depois da página em questão (as páginas originais, imagens e tabelas ficam intactas).
- **Imagens/prints e PDFs digitalizados:** a resposta sai em PDF/Word/TXT com as respostas (a imagem original vem junto no PDF).
- O **arquivo original nunca é alterado** — o resultado é sempre uma cópia.

---

### Modo automático e leitor de imagens
- **Modo automático** (⚙ Configurações → *Automático*): ao anexar o arquivo, o sistema identifica as questões e responde tudo sozinho, usando o estilo salvo em *Personalizar respostas*. Marcando também *Autorizar de antemão o envio*, ele não pergunta a cada documento (só marque se confia nas IAs habilitadas).
- **Leitor de imagens (OCR) local:** instalado automaticamente pelo `INICIAR.bat` (opcional; precisa de Python 3.12 ou 3.11 na maioria dos casos). Com ele, IAs que só leem texto (Groq `gpt-oss`, DeepSeek, OpenRouter sem visão, modelo local) também resolvem prints e PDFs digitalizados: a imagem vira texto no seu PC e só o texto é enviado. Limitações: perde alguns acentos, não entende figuras/gráficos e manuscrito. Se a IA com visão (Gemini) falhar por cota ou sobrecarga, o programa usa o OCR automaticamente.

## 4. Segurança e privacidade

- O programa só aceita conexões do **seu próprio computador** (`127.0.0.1`) e bloqueia pedidos de outros sites.
- **Chaves de API** ficam em `dados/config.json` (permissão restrita) e **nunca são mostradas de volta**, nem enviadas ao navegador (só os 4 últimos caracteres).
- **Nada é enviado a uma IA sem sua autorização**, documento por documento. Se você acrescentar uma nova IA depois, ela só recebe o arquivo se você autorizar de novo.
- **Excluir:** ícone 🗑 em cada item do histórico, “limpar tudo”, ou *Configurações → Apagar todos os documentos*. Por padrão, ao iniciar, o programa apaga documentos com mais de **7 dias** (ajustável; 0 = nunca).
- **Limites de consumo** (Configurações): chamadas por dia, por documento e tamanho máximo de resposta.
- **Serviços pagos ficam bloqueados** até você permitir, com aviso. O programa **não consegue saber o preço exato** cobrado pelo provedor — acompanhe no painel dele.
- Para apagar tudo do computador: feche o programa e apague a pasta `dados`.

---

## 5. O que foi realmente implementado e testado

**Testado automaticamente (47 testes, incluindo o modo site) e no navegador, usando um servidor de IA simulado** (compatível com a API da OpenAI). Isso comprova que o *sistema* funciona — **não mede a qualidade das respostas de uma IA real**:

- Envio de PDF, DOCX, TXT, PNG/JPG; recusa de arquivos falsos/corrompidos; leitura de texto, tabelas e **equações do Word**.
- Identificação de questões (IA), questões ilegíveis/incompletas marcadas e *não* inventadas; detecção local sem IA.
- Autorização antes de enviar; só envia para as IAs autorizadas.
- Fallback automático entre provedores; bloqueio de serviços pagos; limites por documento/dia; erro claro quando a IA não lê imagens.
- Personalização (todas as opções chegam ao prompt), somente alternativas, passo a passo.
- Verificação **local** de cálculos (avaliador seguro, sem `eval`) com nova tentativa se o resultado divergir.
- Revisão automática com correção, segunda análise, refazer questão, edição manual (edição nunca é sobrescrita).
- Pausar / retomar / cancelar; recuperação após reiniciar o programa.
- Exportação **DOCX no próprio arquivo** (alternativa destacada), **TXT**, **PDF no próprio arquivo** (destaque + respostas) e PDF/DOCX reconstruídos; original intacto (comparado por hash).
- Interface completa no Chromium: enviar, autorizar, personalizar, responder, pausar/retomar, editar, refazer, baixar, configurações; instalador (`iniciar.sh`) numa pasta limpa.
- Proteções: bloqueio de Host/Origin externos, IDs de pasta validados, chaves nunca devolvidas pela API.

**NÃO testado (sem chaves/acesso a esses serviços aqui):**
- **Chamadas reais** a Claude, ChatGPT, Gemini, Groq, DeepSeek e OpenRouter. O código segue a documentação de cada API e os formatos de requisição/resposta foram testados com HTTP simulado, mas a primeira chamada real é a que você faz em **Testar conexão**. Nomes de modelos sugeridos podem estar desatualizados (use *Listar modelos*).
- **Qualidade/precisão** das respostas com IAs reais e leitura de manuscritos/gráficos — depende do modelo; por isso existem revisão, segunda análise, indicação de confiança e avisos de dúvida. **Sempre confira as respostas.**
- **`INICIAR.bat` (Windows) e `Iniciar.command` (Mac)** — escritos mas não executados nesses sistemas.
- A pré-visualização de PDF usa o leitor do navegador (não aparece em navegadores sem leitor de PDF; há link para abrir em outra aba).

## 6. Limitações conhecidas
- Questões numeradas **automaticamente** pelo Word (listas) não trazem o número no texto; a IA pode numerar por conta própria, e a posição da resposta no DOCX pode ser aproximada (nesse caso vai para “questões não localizadas”, no fim).
- Respostas no PDF “no próprio arquivo” dependem de o PDF ter texto selecionável; em PDFs digitalizados tudo vai nas páginas de complemento.
- Fórmulas são tratadas como texto simples (x², √, ½), não como equações formatadas.
- Caixas de texto, cabeçalhos/rodapés do Word e arquivos EMF/WMF não são lidos.
- Limite: 60 MB e 200 páginas por arquivo.
- As IAs gratuitas têm limites por minuto/dia; documentos grandes podem levar tempo ou parar por cota (o programa tenta a próxima IA e avisa).

## 7. Problemas comuns
| Problema | Solução |
|---|---|
| “Python não encontrado” | Instale o Python marcando *Add to PATH* e abra de novo. |
| Falha ao instalar bibliotecas | Verifique a internet; em redes de escola/empresa o acesso a `pypi.org` pode estar bloqueado. |
| “Chave de API recusada” | Cole a chave de novo (sem espaços) e use *Testar conexão*. |
| “Limite de uso da IA atingido” | Cota gratuita acabou: aguarde ou habilite outra IA como reserva. |
| “Nenhuma IA habilitada e autorizada” | Configurações de IA → habilite e salve; depois autorize o envio. |
| A porta 5055 está ocupada | O programa usa a próxima porta livre; veja o endereço na janela preta. |

---

## Para desenvolvedores
```
python -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
.venv/bin/python -m pytest tests        # 47 testes
python tools/make_zip.py                 # gera dist/Automatic-Study-System.zip
```
Estrutura: `app/` (backend Flask: `providers.py` IAs+fallback, `extract.py` arquivos, `questions.py` identificação, `solver.py` resolução/revisão, `mathcheck.py` cálculo, `export.py` saída, `docs.py` tarefas) e `app/static/` (interface sem build).
As fontes DejaVu em `app/fonts/` têm licença livre (ver `LICENSE-DejaVu.txt`).
