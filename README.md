# Lexis i+1 — Estado Atual e Roadmap

Aplicativo web local progressivo de inglês (atualmente **A2 → B2**, com roadmap planejado até **C2**) focado no **TOEFL iBT pós-janeiro de 2026**, construído com **TDD estrito** e motor **i+1 determinístico** (no máximo 1 palavra desconhecida por frase).

## O que já foi feito

### 1. Arquitetura e Stack
- **Backend**: Python 3.10 + Flask 3.1 + SQLite3 (`data/lexis.db`) + `httpx`, sem dependências externas além das já instaladas.
- **Frontend**: SPA em HTML5, CSS3 e JavaScript ES6 (`templates/index.html`, `static/styles.css`, `static/app.js`), com visual editorial limpo, responsivo e suporte a `prefers-reduced-motion`.
- **Qualidade e TDD**:
  - **Backend**: **229 testes automatizados** (`pytest` — unitários, integração e E2E em servidor local) com **100% de cobertura** (1837/1837 statements) no pacote `tutor/`, incluindo prova matemática fim a fim garantindo que 100% dos exemplos e exercícios dos 15 tópicos respeitam `unknown_count <= 1`.
  - **Frontend**: **9 testes automatizados** (`node --test` + `jsdom` + `c8`) com **100% de cobertura** em statements, branches, functions e lines em `static/app.js`.

### 2. Motor `i+1` e Progressão Cumulativa
- **Tokenizador e lematizador (`tutor/tokenizer.py`)**: preserva pontuação/espaços, expande contrações (`doesn't`, `she's`, `won't` etc.), lematiza formas regulares e irregulares, ignora nomes próprios/números e classifica frases em `review` (0 novas), `i_plus_1` (1 nova) ou `too_hard` (2+ novas).
- **Grafo de pré-requisitos e reciclagem (`tutor/progression.py`)**: após dominar um conceito (ex.: `he/she/it` em `g02`), as aulas seguintes priorizam e exibem os conceitos reciclados nos exemplos e exercícios.
- **Trava de domínio real**: um tópico só é concluído com **>= 80% de acerto sem uso de dica**. Dicas usadas desqualificam o crédito de domínio do item.
- **Reforço adaptativo**: dois erros consecutivos na sessão inserem automaticamente um exercício simplificado (`remedial`) focado no ponto de erro.
- **Transição PT → EN**: começa com explicações em português e exemplos em inglês no nível A2, migrando para modo bilíngue (inglês predominante) ao atingir 65% da Fase 1 dominada.
- **Repetição espaçada (`tutor/srs.py`)**: algoritmo SM-2 adaptado com intervalos de 1, 3, 7, 14 e 30 dias (reset para 1 dia em caso de erro).

### 3. Currículo da Fase 1 (15 tópicos) e Diagnóstico
- **Diagnóstico inicial (`tutor/diagnostic.py`)**: 5 questões cobrindo `he/she/it`, ordem das palavras, *Past Simple* vs *Present Perfect*, vocabulário em contexto e ortografia (*spelling*), sem expor gabarito antes do envio.
- **Vocabulário base (`tutor/base_vocab.py`)**: léxico A1/A2 pré-carregado com traduções em português (544 palavras no total junto às palavras-alvo; 529 conhecidas e 15 desconhecidas no estado inicial, uma por tópico).
- **Currículo (`tutor/curriculum_data.py`)**: 15 subtópicos progressivos de gramática estrutural, prefixos/sufixos, ortografia ativa e *collocations* acadêmicas, cada um com explicação curta, vínculo explícito ao TOEFL iBT 2026, 4+ exercícios principais e 1+ exercício de reforço.
- **Prévia da Fase 2**: estrutura das 4 seções oficiais pós-janeiro de 2026 (*Reading*, *Listening*, *Writing*, *Speaking*), sem formatos obsoletos.

### 4. Exercícios e Correção
- **Avaliador determinístico (`tutor/evaluator.py`)** para 5 formatos:
  - `fill_blank` (lacunas gramaticais e de vocabulário)
  - `sentence_order` (construtor interativo estilo *Build a Sentence*)
  - `complete_word` (ortografia estilo *Complete the Words*)
  - `error_correction` (correção completa da frase, sem validar meia-resposta)
  - `free_write` (feedback em 3 partes: *Gramática e ortografia*, *Naturalidade e vocabulário* e *Versão nível B2*)

### 5. Modo Híbrido com IA (OpenRouter + Gemini)
- **Cliente multi-provedor (`tutor/ai_client.py`)**:
  - **OpenRouter** como padrão (`https://openrouter.ai/api/v1/chat/completions`, modelo padrão `google/gemini-2.0-flash-001`, autenticação Bearer e parse seguro de JSON com ou sem cercas markdown).
  - **Gemini direto** (`gemini-2.5-flash` por padrão) com modelo e chave independentes.
  - **Failover automático (`FailoverAIClient`)**: escolha de chave primária e secundária nas Configurações; se a primária atingir limite (`429`, `402`), erro de autenticação ou indisponibilidade, a secundária assume automaticamente.
- **Prática com IA — quantidade configurável (`tutor/ai_practice.py`)**:
  - Disponível diretamente na tela **Hoje**, com filtro opcional por tópico ou *Mix inteligente* (tópicos dominados + tópico atual + erros recentes), escolha de quantidade (**5, 10, 15 ou 20 questões**) e seletor de dificuldade **Fácil / Difícil** (**Difícil por padrão**, com alternância individual por questão).
  - Geração em lote misturando aleatoriamente 5 formatos: `fill_blank`, `translate_pt_en` (PT → EN), `error_correction`, `sentence_order` e `complete_word` com `base_word` visível no modo fácil ou após responder (arquitetura já reservada para `audio_dictation` futuro).
  - Indicador visual de geração em andamento exibindo método ativo (provedor/modelo e fallback automático) e tempo decorrido.
  - Validação estrita `i+1` local (`unknown_count <= 1`) em cada questão com retry automático solicitando substituições apenas para frases rejeitadas, além de tratamento seguro para respostas JSON retornadas como lista no topo.
  - Correção pela IA com explicação técnica e reescrita nível B2 (fallback determinístico se a API falhar). Erros vão automaticamente para a fila SRS e atualizam a sequência diária sem pular a trava da Fase 1.
- **Proteção estrita `i+1`**: toda frase extra gerada pela IA passa pelo analisador local antes de aparecer na tela; se tiver 2+ palavras desconhecidas, é descartada e substituída por fallback validado.
- **Segurança**: chave salva apenas no SQLite local, mascarada em `GET /api/settings` e omitida em `/api/export`.

### 6. Interface Diária (SPA)
- Abertura direta no diagnóstico (primeiro uso) ou na tela **Hoje** (próxima lição, fila SRS, progresso da Fase 1 e testador rápido de frases `i+1`).
- **Palavras clicáveis em todas as frases em inglês**: popover com lema, tradução e botão 1-clique para alternar entre `Conhecida` e `Não sei`, recalculando imediatamente todas as frases visíveis.
- **Erros legíveis e completos**: avisos inline e toasts de erro exibem prévia com botão **Ver mais**, abrindo um popup com mensagem completa, metadados técnicos e ação **Copiar erro**.
- Abas **Trilha**, **Léxico i+1** (busca + filtros segmentados + ordenação clicável por `Palavra`, `Tradução` e `CEFR` + alternância rápida) e **Configurações** (provedor OpenRouter/Gemini com chave primária/secundária e toggle de visibilidade, modelo, chave, backup JSON, refazer diagnóstico e reset).

### Estrutura de Arquivos
- `app.py` / `run.sh` — inicialização local do servidor
- `tutor/` — núcleo de domínio, currículo, persistência e API Flask
- `templates/index.html`, `static/styles.css`, `static/app.js` — interface web
- `tests/` — suíte de testes unitários, de integridade `i+1`, persistência, integração, E2E em servidor local e testes DOM/cobertura de frontend (`tests/frontend/`)

### Como rodar e testar
```bash
# Iniciar o app localmente em http://127.0.0.1:5000
./run.sh

# Rodar todos os testes de backend com cobertura (100%)
python3 -m pytest -v --cov=tutor --cov-report=term-missing

# Rodar testes de frontend com cobertura (100% statements, branches, functions e lines)
npm run test:frontend:cov
```

---

## Próximas Features (Roadmap)

### Etapa 2A — Refinamento da Fase 1 e Qualidade de Vida
- [x] **Botão "Testar conexão"** nas Configurações para validar chave e modelo da OpenRouter/Gemini antes de salvar.
- [x] **Importação de backup JSON** (restaurar progresso exportado diretamente pela interface, preservando chaves de API locais).
- [x] **Painel de erros recorrentes** agrupando os tipos de falha mais frequentes por tag gramatical (ex.: `he_she_it`, `spelling`, `past_contrast`) com contagem por origem (lição/IA) e atalho de revisão na tela Hoje.
- [x] **Geração de exercícios completos extras via IA** (bateria configurável de 5/10/15/20 questões na tela Hoje, validadas pelo motor determinístico `i+1` e corrigidas pela IA com fallback local).
- [x] **Expansão do banco local de exemplos e vocabulário** (678 lemmas únicos em `base_vocab.py` com *Academic Word List* e vocabulário cotidiano de campus, e 6 exemplos `i+1` por tópico nos 15 tópicos da Fase 1).
- [x] **Inspeção visual automatizada** em desktop (`1280x800`) e mobile (`390x844`) via Firefox headless (`scripts/visual_inspect.py` + `tests/test_visual_inspection.py`).

### Etapa 2B — Áudio, Fonética, Listening e Speaking (TOEFL iBT 2026)
- [ ] **Camada de áudio (TTS/STT)** via Web Speech API (gratuita no navegador) ou provedor externo opcional.
- [ ] **Questão de ditado em áudio (`audio_dictation`)** na prática de 10 questões com IA (ouvir frase validada em `i+1` e transcrever).
- [ ] **Módulo de Fonética para falantes de português**: sons críticos (*th*, vogais curtas vs longas, *r* inicial, terminações *-ed*/*-s*), *connected speech* (ligações, reduções, *schwa*), *word stress* e entonação.
- [ ] **Tarefas de Listening (~29 min, adaptativo)**:
  - *Listen and Choose a Response*
  - *Listen to a Conversation*
  - *Listen to an Announcement*
  - *Listen to an Academic Talk* com espaço de *note-taking* rápido
- [ ] **Tarefas de Speaking (~8 min)**:
  - *Listen and Repeat* (7 itens)
  - *Take an Interview* (4 itens com feedback estruturado)

### Etapa 2C — Fase 2 Completa (Reading & Writing TOEFL iBT 2026)
- [ ] **Reading cronometrado (~30 min, adaptativo)**:
  - *Complete the Words* (baterias de preenchimento de metade de palavras por contexto e *spelling*)
  - *Read in Daily Life* (avisos, mensagens e e-mails curtos)
  - *Read an Academic Passage* (~200 palavras com ideia principal, detalhes, vocabulário em contexto e inferência)
- [ ] **Writing cronometrado (~23 min)**:
  - *Build a Sentence* (baterias de 10 itens)
  - *Write an Email* (~7 min com checklist dos pontos pedidos e registro adequado)
  - *Write for an Academic Discussion* (parágrafo argumentativo curto com correção nas 3 dimensões e reescrita B2)
- [ ] **Estimativa na escala oficial 1 a 6** alinhada ao CEFR.

### Etapa 3 — Consolidação e Simulados
- [ ] **Input graduado B1 → B2**: textos curtos de leitura diária filtrados automaticamente pelo vocabulário conhecido (`i+1`).
- [ ] **Modo *shadowing*** com controle de velocidade e pausa por frase.
- [ ] **Simulados completos de 90 minutos sem intervalo**, treinando gestão de tempo e resistência sob fadiga com relatório final por seção.

### Etapa 4 — Progressão Avançada (C1 → C2)
- [ ] **Currículo e vocabulário C1/C2**: estruturas avançadas, nuances acadêmicas, expressões idiomáticas e léxico de alta precisão (com validação estrita `i+1`).
- [ ] **Reescrita progressiva nos prompts de IA**: evoluir o alvo de correção (`b2_rewrite`) dinamicamente de **B2 → C1 → C2** conforme o nível CEFR atual do aluno.
- [ ] **Mapeamento completo na escala oficial 1 a 6** do TOEFL iBT 2026 alinhada ao CEFR até **C2**.
- [ ] **Input graduado avançado (C1 → C2)**: textos acadêmicos e argumentativos mais complexos filtrados pelo vocabulário conhecido.
