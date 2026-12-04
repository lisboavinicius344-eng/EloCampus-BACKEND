# ELO Campus — Documentação da API para o frontend

Este documento descreve a API do ELO Campus para o frontend: endereço,
login, permissões e todas as rotas, com campos e exemplos.

---

## 1. Configuração

No `assets/js/runtime-config.js`:

```js
window.ELO_API_BASE_URL = "https://elocampus-backend.iqxn2g.easypanel.host/api";
window.ELO_DATA_MODE = "api";
```

No Easypanel, o valor vem da variável `ELO_API_BASE_URL` do serviço do
front. Desde 26/11/2026 o sistema está no servidor novo (`iqxn2g`); os
endereços antigos (`a6ti6s`) não existem mais.

O backend já aceita chamadas (CORS) destes endereços:

- `https://elocampus.com.br`
- `https://www.elocampus.com.br`
- `https://elocampus-frontend.iqxn2g.easypanel.host`

Para liberar outro endereço (ex.: `http://localhost:5500` em testes),
peça para incluí-lo na variável `CORS_ORIGINS` do backend.

As rotas funcionam com ou sem a barra final
(`/equipamentos` e `/equipamentos/` são iguais).

---

## 2. Convenções

### Identificadores

| Recurso | Tipo do `id` | Exemplo |
|---|---|---|
| Usuários (contas) | **UUID** (texto) | `"3f6c1e2a-9b7d-4c1e-8a2f-0d9e5b7c4a11"` |
| Solicitantes | **texto** (até 250 caracteres; o banco gera um UUID) | `"8f38fcd1-2c4b-4e0a-9f1d-7a6b5c4d3e2f"` |
| Solicitações de acesso | **UUID** (texto) | |
| Equipamentos, empréstimos, reservas, categorias, manutenções, histórico | número inteiro | `12` |

- **Ids de pessoas não são números**: não use `Number(...)`,
  `parseInt` nem `<input type="number">` com eles; envie e compare
  como **texto**.
- Nas URLs, use `encodeURIComponent(id)`.

### Datas

- **Enviar:** formato ISO 8601 **com fuso horário**.
  Exemplo: `"2026-11-03T18:00:00-03:00"` ou `new Date(...).toISOString()`.
- **Receber:** ISO 8601 em UTC, ex.: `"2026-11-03T21:00:00+00:00"`.
  Use `new Date(valor)` para exibir no horário local.

### Respostas

As respostas de sucesso vêm "embrulhadas" em um objeto com o nome do
recurso, por exemplo `{ "equipamentos": [...] }` ou
`{ "mensagem": "...", "equipamento": {...} }`.

**Exceções:** `/historico`, `/dashboard/resumo` e `/consulta-qr`
devolvem os dados diretamente (veja cada rota).

### Erros

Todos os erros vêm em JSON, sempre no campo **`erro`**:

```json
{ "erro": "A data final deve ser posterior à data inicial." }
```

| Status | Quando acontece | O que o frontend deve fazer |
|---|---|---|
| `400` | Dados inválidos ou regra de negócio violada | **Mostrar o texto de `erro` ao usuário** — as mensagens já são escritas para isso |
| `401` | Sem login, token inválido ou **expirado** | Voltar para a tela de login |
| `403` | Usuário logado, mas sem permissão | Mostrar o texto de `erro` |
| `404` | Registro ou rota não encontrada | Mostrar o texto de `erro` |
| `429` | Muitas tentativas seguidas (login, "Esqueci minha senha", "Solicitar acesso") | Mostrar o texto de `erro`, que diz quanto esperar (o cabeçalho `Retry-After` traz os segundos) |
| `500` | Erro interno | Mensagem genérica ("tente novamente") |

---

## 3. Login, primeiro acesso e sessão

### Como funciona o primeiro acesso

Ninguém escolhe senha ao criar a conta. O fluxo é:

1. A conta é criada: um **aluno ou professor** pede acesso em
   **"Solicitar acesso"** e o **admin aprova** (seção 13.1); ou o
   admin cria uma conta da **equipe** (seção 13).
2. A pessoa recebe por **e-mail**, automaticamente, uma **senha
   provisória**, válida por **24 horas**.
3. Ela entra com essa senha. O login responde
   `"deve_trocar_senha": true`.
4. **A senha provisória vale um único acesso**: nesse login ela é
   trocada no banco e não entra mais. O frontend leva direto para a
   tela **"Criar sua senha"**, que chama `POST /auth/trocar-senha`
   com o token desse login.
5. A partir daí, tudo funciona normalmente.

Se a pessoa sair antes de criar a senha, usa **"Esqueci minha
senha"** para receber outra (que também vale um único acesso).

Enquanto a senha não for trocada, **qualquer outra rota responde 403**
com `"codigo": "TROCA_DE_SENHA_OBRIGATORIA"` — use esse código para
redirecionar à tela de criação de senha.

### `POST /auth/login` — público

```json
{ "email": "ana@escola.edu.br", "senha": "minhasenha" }
```

**200**

```json
{
  "mensagem": "Login realizado com sucesso.",
  "token": "eyJ1c3VhcmlvX2lkIjozfQ.Z...",
  "usuario": {
    "id": "3f6c1e2a-9b7d-4c1e-8a2f-0d9e5b7c4a11",
    "nome": "Ana Beatriz Lima",
    "email": "ana@escola.edu.br",
    "papel": "aluno",
    "solicitante_id": "8f38fcd1-2c4b-4e0a-9f1d-7a6b5c4d3e2f",
    "deve_trocar_senha": false,
    "master": false
  }
}
```

`master: true` só para o **administrador master**: um admin cujo e-mail
está na variável `ADMIN_MASTER_EMAILS` do backend. Só ele deve ver os IDs
das pessoas nas telas e pode zerar os dados (seção 18). O campo também
vem em `GET /auth/perfil` e em cada usuário de `GET /usuarios`.

Se `usuario.deve_trocar_senha` for `true`, a mensagem é
"Crie sua nova senha para continuar." — **guarde o token**
e vá para a tela de criação de senha.

**401**

- `{ "erro": "E-mail ou senha inválidos." }`
- `{ "erro": "Sua senha provisória expirou. Use \"Esqueci minha senha\" para receber uma nova." }`

**429** depois de **5 senhas erradas na mesma conta** (ou 20 a partir do
mesmo endereço) em 15 minutos: `{ "erro": "Muitas tentativas. Aguarde 15
minutos e tente novamente." }`. Enquanto durar o bloqueio, nem a senha
certa entra. Um login certo zera a contagem da conta.

> ⚠️ O login responde **401** quando a senha está errada. Como o
> `requisitar` atual redireciona para o login em qualquer 401, faça a
> chamada de login **fora** dessa função (ou trate esse caso), para
> conseguir mostrar a mensagem de erro.

- O login é **por e-mail** (maiúsculas e minúsculas não importam).
- Envie o token em todas as outras chamadas:
  `Authorization: Bearer <token>`
- O token vale **1 hora**. Depois disso a API responde 401 e o usuário
  precisa entrar de novo.
- Contas desativadas não conseguem entrar, e tokens de contas
  desativadas param de funcionar imediatamente.

### `POST /auth/esqueci-senha` — público

Botão **"Esqueci minha senha"** (`recuperar-senha.html`).

```json
{ "email": "ana@escola.edu.br" }
```

**200**, sempre com a mesma resposta, exista o e-mail ou não (assim a
tela não revela quem tem conta):

```json
{ "mensagem": "Se o e-mail estiver cadastrado, você receberá em instantes uma senha provisória. Ela vale por pouco tempo; sua senha atual continua funcionando até você usá-la." }
```

**400** só quando o e-mail é inválido: `{ "erro": "Informe um e-mail válido." }`.

Como funciona:

1. Se o e-mail for de uma conta **ativa**, o backend gera uma senha
   provisória e a envia pelo n8n (evento `recuperacao_senha`).
2. Ela vale **60 minutos** (variável `SENHA_RECUPERACAO_MINUTOS`).
3. **A senha atual continua valendo.** Um pedido feito por outra pessoa
   não tira o acesso de ninguém.
4. Se a pessoa entrar com a **senha atual**, o pedido é cancelado.
5. Se entrar com a **senha provisória**, ela vira a senha da conta e o
   login responde `deve_trocar_senha: true`: o mesmo fluxo do primeiro
   acesso (tela "Criar sua senha").
6. Pedidos repetidos para a mesma conta em menos de **2 minutos** são
   ignorados (sem novo e-mail), com a mesma resposta 200.

### `POST /auth/trocar-senha` — logado (inclusive com senha provisória)

Usada no primeiro acesso e também para trocar a senha depois.

- **Criar a senha** (login com `deve_trocar_senha: true`): basta
  `{ "nova_senha": "..." }`. A senha provisória já foi consumida no
  login; `senha_atual`, se vier, é ignorada.
- **Trocar a senha** (conta já ativa): `senha_atual` é obrigatória.

```json
{ "senha_atual": "minhaSenhaAntiga", "nova_senha": "minhaSenhaNova" }
```

**200** — `{ "mensagem": "Senha alterada com sucesso.", "token": "..." }`

**Trocar a senha encerra todos os logins anteriores**, em qualquer
aparelho, inclusive o token usado nesta chamada, que passa a responder
401 ("Sua senha foi alterada. Faça login novamente."). Use o `token` da
resposta para continuar logado, ou leve a pessoa de volta ao login. O
mesmo vale quando o admin reenvia a senha e quando uma senha de
recuperação é usada.

Erros (400): nova senha com menos de 8 caracteres; na troca comum,
senha atual ausente ou incorreta, ou nova senha igual à atual.

### `GET /auth/perfil` e `PUT /auth/perfil` — logado

Tela **"Configuração do perfil"**. Cada pessoa vê e edita só a própria
conta (o id vem do token).

**GET** → **200**

```json
{
  "perfil": {
    "id": "3f6c1e2a-9b7d-4c1e-8a2f-0d9e5b7c4a11",
    "nome": "Ana Beatriz Lima",
    "email": "ana@escola.edu.br",
    "papel": "aluno",
    "solicitante_id": "8f38fcd1-2c4b-4e0a-9f1d-7a6b5c4d3e2f",
    "telefone": "(77) 99999-0000",
    "matricula": "2024001",
    "setor": "Informática",
    "editaveis": ["nome", "telefone"]
  }
}
```

`editaveis` diz quais campos a tela deve liberar: aluno e professor
editam **nome e telefone**; admin e operador, só o **nome**.

**PUT** — envie só o que mudou:

```json
{ "nome": "Ana Beatriz Lima", "telefone": "(77) 99999-0000" }
```

→ **200** `{ "mensagem": "Perfil atualizado com sucesso.", "perfil": {...} }`

- `telefone` vazio (`""` ou `null`) apaga o telefone.
- No aluno e no professor, o nome muda também no cadastro de
  solicitante (aparece igual nos empréstimos).
- **O e-mail não é editável** (é o login e o endereço da senha): 400.
- Erros (400): nome vazio ou com mais de 120 caracteres, telefone
  inválido, telefone em conta da equipe.

### `POST /auth/solicitar-acesso` — público

Tela **"Solicitar acesso"** (alunos e professores). O endereço antigo
`POST /auth/cadastro-aluno` continua funcionando igual.

```json
{
  "nome": "Ana Beatriz Lima",
  "email": "ana@escola.edu.br",
  "tipo": "aluno",
  "matricula": "2024001",
  "mensagem": "Sou do 3º semestre de Informática"
}
```

- Obrigatórios: `nome` e `email`.
- Opcionais: `tipo` (`aluno` ou `professor`; o admin confirma na
  aprovação), `matricula`, `mensagem` (até 500 caracteres).
- Se a variável `ACESSO_DOMINIOS_PERMITIDOS` estiver configurada no
  backend (ex.: `ufob.edu.br`), só e-mails desses domínios são aceitos.

**200**, sempre com a mesma resposta (pedido novo, pedido repetido ou
e-mail que já tem conta), para a tela não revelar quem tem acesso:

```json
{ "mensagem": "Solicitação enviada. Quando a administração aprovar, você receberá no e-mail uma senha provisória para o primeiro acesso. Se você já tem conta, use \"Esqueci minha senha\"." }
```

**400** quando faltam dados ou o e-mail é inválido. Nenhum e-mail é
enviado neste momento: ele só sai quando o admin aprova.

---

## 4. Papéis e permissões

| Papel na API | Nome no frontend hoje | Quem é |
|---|---|---|
| `admin` | `administrador` | Administração |
| `operador` | `operador` | Equipe de atendimento |
| `aluno` | `aluno` | Usuário final |
| `professor` | `professor` | Usuário final com acesso a equipamentos restritos |

> O perfil `servidor` do frontend não tem login na API. Servidores
> existem apenas como **solicitantes** (pessoas que recebem empréstimos
> registrados pela equipe).

| Funcionalidade | admin | operador | aluno / professor |
|---|:-:|:-:|:-:|
| Painel (resumo) | ✅ | ✅ | ✅ |
| Ver equipamentos e categorias | ✅ | ✅ | ✅ |
| Cadastrar/editar/baixar equipamentos e categorias | ✅ | ✅ | ❌ |
| Solicitantes | ✅ | ✅ | só o próprio cadastro |
| Ver empréstimos | todos | todos | só os próprios |
| Registrar empréstimo e devolução | ✅ | ✅ | ❌ |
| Criar reserva | ✅ | ✅ | ✅ (em nome próprio) |
| Aprovar/rejeitar reserva | ✅ | ✅ | ❌ |
| Cancelar reserva | ✅ | ✅ | só as próprias |
| Manutenções e histórico | ✅ | ✅ | ❌ |
| Gestão da equipe (`/usuarios`) | ✅ | ❌ | ❌ |
| Consulta por QR Code | ✅ | ✅ | ✅ (também sem login) |

**Regra de elegibilidade:** equipamentos com
`"elegibilidade": "somente_funcionarios"` só podem ser reservados ou
emprestados para professores, servidores e técnicos. Para alunos, a API
responde 400 com a explicação.

---

## 5. Painel e consulta por QR Code

### `GET /dashboard/resumo` — qualquer usuário logado

Devolve os números diretamente (sem embrulho):

```json
{
  "total": 18,
  "disponiveis": 9,
  "emprestados": 4,
  "atrasados": 2,
  "manutencao": 2,
  "inativos": 1
}
```

### `GET /consulta-qr/<codigo>` — público

Com `?por=id`, o código é o **ID** do equipamento e só o ID é procurado
(é o que a etiqueta `/q/<id>` usa). Um endereço `…/q/<id>` ou `…?id=<id>`
lido pela câmera também é tratado como ID.

Aceita o **QR Code**, o **número de patrimônio** (sem diferenciar
maiúsculas) ou o **ID**. Também aceita a URL gravada no QR Code: usa os
parâmetros `codigo`, `patrimonio`, `qr` ou `id`, ou o último trecho do
caminho. Envie com `encodeURIComponent(codigo)`, como o `api.js` já faz.

**200**

```json
{
  "equipamento": {
    "id": 2,
    "nome": "Projetor Epson X49",
    "patrimonio": "PRJ-0017",
    "numero_patrimonio": "PRJ-0017",
    "categoria": "Projeção",
    "setor": "Audiovisual",
    "localizacao": "Sala 12",
    "estado_conservacao": "bom",
    "status": "emprestado",
    "situacao": "atrasado"
  },
  "emprestimo": {
    "id": 4,
    "solicitante": "Prof. Ricardo Alves",
    "data_emprestimo": "2026-10-20T13:20:00+00:00",
    "data_prevista_devolucao": "2026-10-23T21:00:00+00:00",
    "atrasado": true
  }
}
```

- `emprestimo` só é preenchido para **admin e operador**. Para
  visitantes, alunos e professores ele vem `null` (privacidade).
- **404** — `{ "erro": "Nenhum equipamento corresponde a esse código." }`

O `qr.js` atual já lê `nome`, `patrimonio`, `situacao` e `setor`, então
a tela funciona sem alterações.

---

## 6. Equipamentos

### Objeto equipamento

```json
{
  "id": 2,
  "nome": "Projetor Epson X49",
  "numero_patrimonio": "PRJ-0017",
  "categoria_id": 3,
  "categoria": "Projeção",
  "setor": "Audiovisual",
  "localizacao": "Sala 12",
  "estado_conservacao": "bom",
  "status": "disponivel",
  "situacao": "disponivel",
  "qr_code": "QR-PRJ-0017",
  "observacoes": null,
  "elegibilidade": "todos",
  "criado_em": "2026-10-01T12:00:00+00:00"
}
```

| Campo | Valores |
|---|---|
| `estado_conservacao` | `novo`, `bom`, `regular`, `danificado` (condição física) |
| `status` | `disponivel`, `emprestado`, `manutencao`, `baixado` (definido pelo backend) |
| `situacao` | `disponivel`, `emprestado`, `atrasado`, `manutencao`, `inativo` (para exibir) |
| `elegibilidade` | `todos`, `somente_funcionarios` |

### Rotas

| Método e rota | Quem | Descrição |
|---|---|---|
| `GET /equipamentos` | logado | `{ "equipamentos": [...] }` |
| `GET /equipamentos/<id>` | logado | `{ "equipamento": {...} }` |
| `POST /equipamentos` | admin, operador | Cadastra → **201** `{ "mensagem", "equipamento" }` |
| `PUT /equipamentos/<id>` | admin, operador | Atualiza → `{ "mensagem", "equipamento" }` |
| `PATCH /equipamentos/<id>/inativar` | admin, operador | Dá baixa → `{ "mensagem", "equipamento" }` |

**Corpo de `POST` e `PUT`:**

```json
{
  "nome": "Projetor Epson X49",
  "categoria_id": 3,
  "numero_patrimonio": "PRJ-0017",
  "setor": "Audiovisual",
  "localizacao": "Sala 12",
  "estado_conservacao": "bom",
  "qr_code": "QR-PRJ-0017",
  "observacoes": "Acompanha controle remoto",
  "elegibilidade": "todos"
}
```

- Obrigatórios: `nome` e a categoria, de um destes dois jeitos:
  - `categoria_id`: uma categoria já cadastrada e ativa;
  - `categoria`: o **nome** da categoria. Se ainda não existir, ela é
    criada na hora (sem diferenciar maiúsculas nem espaços extras). Assim
    o formulário de equipamento funciona mesmo com o banco vazio.
    Categoria desativada é recusada (400).
  - Se vierem os dois, vale o `categoria_id`.
- **Foto (`imagem`)**, opcional, no mesmo corpo do `POST`/`PUT`:
  - uma data URL (`data:image/jpeg;base64,...`, como devolve o
    `FileReader.readAsDataURL`) grava ou troca a foto;
  - `null` remove a foto;
  - ausente (ou `""`) mantém a foto atual. **Na edição, só envie
    `imagem` se a pessoa escolheu outra foto ou clicou em remover.**
  - Formatos: JPG, PNG, WebP ou GIF (o tipo é conferido pelo conteúdo;
    SVG é recusado). Pode enviar a foto **original, de até 10 MB**:
    o backend comprime para **no máximo 200 KB** (até 1280 px no maior
    lado, JPEG; aplica a rotação do celular; fundo transparente vira
    branco). Fotos que já têm até 200 KB são guardadas como vieram.
    Corpo acima de 15 MB responde 413.
- A resposta traz `imagem_url` (ou `null`), **relativa à base da API**:
  `"/equipamentos/7/imagem?v=1793214215"`. No front:
  `img.src = API_BASE_URL + equipamento.imagem_url`.

### `GET /equipamentos/<id>/qrcode` — público

Imagem do QR Code da etiqueta. Pública pelo mesmo motivo da foto: a tag
`<img>` não envia o token.

- `?formato=svg` (padrão) ou `?formato=png`; `?baixar=1` faz o navegador
  baixar o arquivo (`qrcode-<código>.svg`).
- O QR grava um **endereço curto com o ID** do equipamento, por exemplo
  `https://…/q/36`. O site (Nginx) leva esse endereço à página do item
  dentro do sistema; a leitura dentro do sistema também entende o
  endereço. Endereço curto = QR com poucos módulos, legível com **2,5 cm**.
- O início do endereço vem de `QR_ITEM_URL`; sem ela, o mesmo site de
  `QR_CONSULTA_URL` com o caminho `/q`. **Etiqueta impressa não muda**:
  defina o endereço definitivo antes de imprimir, e imprima depois de
  "Zerar dados" (ele reinicia os IDs).
- Etiquetas antigas (`consulta-qr.html?codigo=…`) continuam funcionando.
- O objeto equipamento traz `qr_imagem_url` (relativa à base da API, como
  `imagem_url`) e `qr_url` (o endereço gravado no QR).
- A imagem tem margem branca de 2 módulos.
- 404 se o equipamento não existir; 400 para formato inválido.

### `GET /equipamentos/<id>/imagem` — público

Devolve a foto (o arquivo da imagem, não JSON), para usar direto em
`<img src>`; a tag `<img>` não envia o token, por isso a rota é pública,
como a consulta por QR. 404 se o equipamento não tiver foto. O `?v=` da
`imagem_url` muda a cada troca de foto, então o navegador pode guardar
a imagem em cache sem mostrar a antiga.
- O `PUT` substitui todos os campos — envie o objeto completo. A única
  exceção é `elegibilidade`: se não for enviada, o valor atual é mantido.
- **O `status` não é enviado pelo frontend**: o backend calcula
  (`danificado` → `manutencao`; equipamento emprestado ou baixado mantém
  o status).
- Patrimônio repetido → 400 "Já existe um equipamento com esse número de patrimônio."
- Não é possível mudar a conservação de um equipamento emprestado (isso
  é feito na devolução) nem dar baixa em equipamento emprestado.

> **Não existe `DELETE`.** Equipamentos nunca são apagados, para
> preservar o histórico: use `PATCH /equipamentos/<id>/inativar`.

**Baixa (`PATCH /equipamentos/<id>/inativar`):**
- corpo opcional `{ "observacoes": "motivo" }` (até 500 caracteres): o
  motivo vai para a descrição da baixa no histórico;
- recusada (400) para equipamento **emprestado** ou que esteja em
  **reserva pendente ou aprovada** (a mensagem lista as reservas, para
  cancelar ou rejeitar antes);
- se houver **manutenção aberta**, ela é **cancelada** junto;
- a baixa e o cancelamento vão para o histórico.

---

## 7. Categorias

Objeto: `{ "id", "nome", "descricao", "ativo" }`

| Método e rota | Quem | Corpo / resposta |
|---|---|---|
| `GET /categorias` | logado | `{ "categorias": [...] }` |
| `GET /categorias/<id>` | logado | `{ "categoria": {...} }` |
| `POST /categorias` | admin, operador | `{ "nome", "descricao" }` → **201** |
| `PUT /categorias/<id>` | admin, operador | `{ "nome", "descricao" }` |
| `PATCH /categorias/<id>/desativar` | admin, operador | Recusa se houver equipamentos não baixados na categoria |
| `PATCH /categorias/<id>/reativar` | admin, operador | Recusa (400) se já estiver ativa |

O nome é único sem diferenciar maiúsculas ("Notebook" = "notebook").

---

## 8. Solicitantes

Pessoas que recebem empréstimos e fazem reservas.

```json
{
  "id": "8f38fcd1-2c4b-4e0a-9f1d-7a6b5c4d3e2f",
  "nome": "Ana Beatriz Lima",
  "tipo": "aluno",
  "setor": "Curso de Informática",
  "email": "ana@escola.edu.br",
  "telefone": "(77) 99999-0000",
  "matricula": "2024001",
  "ativo": true,
  "criado_em": "2026-10-01T12:00:00+00:00",
  "tem_conta": false
}
```

- `tipo`: `aluno`, `servidor`, `professor`, `tecnico`, `externo`.
- `email`: **obrigatório para `aluno` e `professor`** (é por ele que a
  pessoa cria a conta) e único entre solicitantes ativos. Guardado em
  minúsculas.
- `matricula`: opcional (matrícula ou SIAPE), única.
- `tem_conta`: se a pessoa já criou a conta de acesso.

| Método e rota | Quem | Corpo / resposta |
|---|---|---|
| `GET /solicitantes` | admin, operador | `{ "solicitantes": [...] }` |
| `GET /solicitantes/<id>` | logado | `{ "solicitante": {...} }` — aluno/professor só o próprio |
| `POST /solicitantes` | admin, operador | `{ "nome", "tipo", "email", "matricula"?, "setor"?, "telefone"? }` → **201** |
| `PUT /solicitantes/<id>` | admin, operador | Mesmo corpo do `POST` |
| `PATCH /solicitantes/<id>/desativar` | admin, operador | 404 se não existir ou já estiver desativado |
| `PATCH /solicitantes/<id>/reativar` | admin, operador | Reativa a pessoa **e a conta dela**. Recusa (400) se já estiver ativo ou se outro solicitante ativo usar o mesmo e-mail |

- **Mudar o tipo** de quem tem conta: aluno ↔ professor atualiza a conta
  junto; virar servidor, técnico ou externo é recusado (400), porque
  esses tipos não têm conta.
- **Desativar** é recusado (400) enquanto a pessoa estiver com algum
  equipamento. Ao desativar, a **conta dela também é desativada** e as
  reservas pendentes ou aprovadas são canceladas.
- **Reativar** não recupera as reservas canceladas na desativação.

---

## 9. Empréstimos

Um empréstimo tem **um ou mais itens** (equipamentos). A devolução é
registrada **por item**; quando o último item é devolvido, o empréstimo
passa para `concluido`.

> **Fluxo:** o aluno/professor **reserva** → a equipe **aprova** → na
> retirada, a equipe usa **`POST /reservas/<id>/retirar`** (seção 10),
> que cria o empréstimo a partir da reserva. O `POST /emprestimos` é
> para retiradas **sem** reserva (atendimento no balcão).

### Objeto empréstimo

```json
{
  "id": 5,
  "solicitante_id": "8f38fcd1-2c4b-4e0a-9f1d-7a6b5c4d3e2f",
  "solicitante": "Ana Beatriz Lima",
  "usuario_responsavel_id": "1b9e7d2c-5f4a-4e3b-9c8d-7e6f5a4b3c2d",
  "usuario_responsavel": "Operador",
  "data_emprestimo": "2026-10-21T12:00:00+00:00",
  "data_prevista_devolucao": "2026-10-24T21:00:00+00:00",
  "status": "em_andamento",
  "observacoes": null,
  "itens": [
    {
      "equipamento_id": 3,
      "equipamento": "Notebook Dell Latitude",
      "numero_patrimonio": "INF-0031",
      "estado_na_retirada": "bom",
      "data_devolucao": null,
      "estado_na_devolucao": null,
      "observacoes": null,
      "recebido_por_id": null,
      "recebido_por": null
    }
  ]
}
```

- `status`: `em_andamento`, `concluido`, `cancelado`.
- `itens` vem em todas as respostas, inclusive na listagem
  `GET /emprestimos`. `numero_patrimonio` é `null` quando o equipamento
  não tem patrimônio.
- `usuario_responsavel` é quem **entregou**; `itens[].recebido_por` (nome)
  e `recebido_por_id` são quem **recebeu a devolução** de cada item, e
  podem ser pessoas diferentes. `null` enquanto o item não volta.
- Atraso: `status = "em_andamento"` e `data_prevista_devolucao` no passado.

### Rotas

| Método e rota | Quem | Descrição |
|---|---|---|
| `GET /emprestimos` | logado | Equipe vê todos; aluno/professor só os próprios → `{ "emprestimos": [...] }` |
| `GET /emprestimos/<id>` | logado | `{ "emprestimo": {...} }` (com `itens`) |
| `POST /emprestimos` | admin, operador | Registra a retirada → **201** |
| `PATCH /emprestimos/<id>/itens/<equipamento_id>/devolver` | admin, operador | Registra a devolução de um item |
| `POST /emprestimos/<id>/cobrar` | admin, operador | Envia na hora um e-mail de cobrança para a pessoa (abaixo) |

**Cobrança (`POST /emprestimos/<id>/cobrar`, sem corpo):** envia pelo n8n
(workflow `enviar-email`, na base `N8N_WEBHOOK_BASE_URL`) um e-mail para quem está com o
equipamento. Se o prazo já passou, o texto é de cobrança de atraso; senão,
é um lembrete da equipe. Cada envio vai para o histórico dos itens
(`tipo_movimentacao: "cobranca"`).

- **200** `{ "mensagem", "enviado_para", "assunto" }`
- **400**: empréstimo encerrado, pessoa sem e-mail no cadastro ou outra
  cobrança do mesmo empréstimo há menos de 10 minutos.
- **404**: empréstimo não encontrado.
- **503**: o e-mail não saiu (n8n fora do ar ou envio não configurado);
  nada é registrado, pode tentar de novo.

**Corpo do `POST /emprestimos`:**

```json
{
  "solicitante_id": "8f38fcd1-2c4b-4e0a-9f1d-7a6b5c4d3e2f",
  "equipamentos": [3, 7],
  "data_prevista_devolucao": "2026-10-24T18:00:00-03:00",
  "observacoes": "Uso em aula prática"
}
```

- O responsável é **o usuário logado** (não é enviado).
- `data_prevista_devolucao` precisa estar no futuro e em **no máximo
  15 dias**.
- Quem tem **equipamento com devolução atrasada** não pega outro
  emprestado nem reserva (400), até a devolução.
- **Limite:** cada pessoa tem no máximo **3 equipamentos ao mesmo
  tempo**, somando os emprestados e os reservados (reservas pendentes
  ou aprovadas). Acima disso, 400 com a contagem atual.
  A retirada de uma reserva não conta de novo.
- Todos os equipamentos precisam estar `disponivel` e não danificados.
- A API recusa (400) equipamentos que **outra pessoa** tem reservados
  (reserva aprovada) dentro do período do empréstimo. A mensagem informa
  quais são; ajuste a data de devolução ou escolha outro equipamento.

**Corpo da devolução:**

```json
{ "estado_na_devolucao": "bom", "observacoes": "Sem avarias" }
```

`estado_na_devolucao`: `bom`, `regular` ou `danificado` (um item não
volta `novo`). Devolvido `danificado`, o equipamento vai para manutenção
e **a manutenção é aberta automaticamente**, com as observações da
devolução; ela aparece em `GET /manutencoes`.

A devolução é **um item por chamada**. Informações de conferência
(acessórios, assinatura) vão em `observacoes`.

---

## 10. Reservas

### Objeto reserva

```json
{
  "id": 12,
  "solicitante_id": "8f38fcd1-2c4b-4e0a-9f1d-7a6b5c4d3e2f",
  "solicitante": "Ana Beatriz Lima",
  "usuario_responsavel_id": null,
  "usuario_responsavel": null,
  "data_inicio": "2026-11-03T13:00:00+00:00",
  "data_fim": "2026-11-03T17:00:00+00:00",
  "status": "pendente",
  "observacoes": "Apresentação do TCC",
  "criado_em": "2026-10-23T15:00:00+00:00",
  "itens": [
    { "equipamento_id": 2, "equipamento": "Projetor Epson X49", "status_equipamento": "disponivel" }
  ]
}
```

A reserva criada pela **equipe** já nasce `aprovada` (só resta retirar ou
cancelar). O pedido de **aluno ou professor** nasce `pendente` e precisa de
aprovação.

`status`: `pendente` → `aprovada` | `rejeitada` | `cancelada`;
`aprovada` → `cancelada` | `concluida` (quando a retirada é registrada).

**`expirada`** é aplicado automaticamente:
- reserva `pendente` cujo **início já passou** sem análise da equipe;
- reserva `aprovada` cujo **fim já passou** sem retirada.

Reserva expirada não pode ser aprovada, cancelada nem retirada.

### Rotas

| Método e rota | Quem | Descrição |
|---|---|---|
| `GET /reservas` | logado | Equipe vê todas; aluno/professor só as próprias → `{ "reservas": [...] }` (com `itens`) |
| `GET /reservas/<id>` | logado | `{ "reserva": {...} }` (com `itens`) |
| `POST /reservas` | logado | Cria a reserva → **201** |
| `PATCH /reservas/<id>/aprovar` | admin, operador | Só reservas `pendente` |
| `PATCH /reservas/<id>/rejeitar` | admin, operador | Só reservas `pendente` |
| `PATCH /reservas/<id>/cancelar` | logado | `pendente` ou `aprovada`; aluno/professor só as próprias |
| `POST /reservas/<id>/retirar` | admin, operador | Registra a retirada: cria o empréstimo e conclui a reserva |

Os `PATCH` não precisam de corpo e respondem
`{ "mensagem", "reserva" }`.

### Registrar a retirada de uma reserva

`POST /reservas/<id>/retirar` — usado quando a pessoa vem buscar o que
reservou. Cria o empréstimo **com os mesmos equipamentos e o mesmo
solicitante** da reserva e muda a reserva para `concluida`, tudo de uma
vez (se algo falhar, nada é gravado).

O corpo é **opcional**:

```json
{
  "data_prevista_devolucao": "2026-11-05T18:00:00-03:00",
  "observacoes": "Retirado pela própria aluna"
}
```

- Sem `data_prevista_devolucao`, a devolução fica para o **fim do
  período reservado** (`data_fim`). Se esse horário já passou, a API pede
  uma data futura (400).
- Sem `observacoes`, usa as observações da reserva.
- O responsável é o usuário logado.
- **Quando:** a partir de **2 horas antes do início** até o **fim** do
  período reservado. Fora disso, 400 com a explicação.

**201**

```json
{ "mensagem": "Retirada registrada com sucesso.", "emprestimo": { "...": "objeto empréstimo da seção 9" } }
```

Erros (400): reserva que não está `aprovada` (inclusive já retirada),
equipamento que deixou de estar disponível ou foi danificado. 404 se a
reserva não existir.

Sugestão de tela: na lista de reservas aprovadas, um botão
**"Registrar retirada"** para a equipe.

**Corpo do `POST /reservas` (aluno/professor):**

```json
{
  "equipamentos": [2],
  "data_inicio": "2026-11-03T10:00:00-03:00",
  "data_fim": "2026-11-03T14:00:00-03:00",
  "observacoes": "Apresentação do TCC"
}
```

- Para aluno/professor, o solicitante vem do login.
- A equipe, ao reservar para alguém, envia também `"solicitante_id"`
  (e opcionalmente `"usuario_responsavel_id"`).
- As datas **precisam ter fuso horário** e `data_fim` deve ser depois de
  `data_inicio`.
- **Limites:** começar no **futuro**, com no máximo **30 dias** de
  antecedência, e durar no máximo **7 dias**.
- Quem tem **equipamento com devolução atrasada** não reserva (400).
- **Limite:** cada pessoa tem no máximo **3 equipamentos ao mesmo
  tempo**, somando os emprestados e os reservados (reservas pendentes
  ou aprovadas). Acima disso, 400 com a contagem atual.
- Equipamentos **emprestados** podem ser reservados, desde que a
  devolução prevista seja **antes** do início da reserva.
- A API recusa (400):
  - equipamentos em **manutenção** ou **baixados** (sem previsão de retorno);
  - períodos que conflitam com outras reservas pendentes/aprovadas;
  - períodos que conflitam com empréstimos em andamento — e, se o
    empréstimo estiver **atrasado**, qualquer período, até a devolução;
  - equipamentos restritos a funcionários (para alunos).
- As mesmas verificações (disponibilidade, conflitos, elegibilidade e
  atraso da pessoa) são refeitas na **aprovação**.

---

## 11. Manutenções (equipe)

```json
{
  "id": 4,
  "equipamento_id": 9,
  "equipamento": "Caixa de som Bose",
  "numero_patrimonio": "AUD-0044",
  "usuario_responsavel_id": "1b9e7d2c-5f4a-4e3b-9c8d-7e6f5a4b3c2d",
  "responsavel": "Operador",
  "descricao_problema": "Chiado no alto-falante",
  "data_abertura": "2026-10-20T13:15:00+00:00",
  "data_conclusao": null,
  "status": "aberta",
  "solucao": null,
  "observacoes": null
}
```

`status`: `aberta`, `em_andamento`, `concluida`, `cancelada`.

| Método e rota | Corpo / resposta |
|---|---|
| `GET /manutencoes` | `{ "manutencoes": [...] }` |
| `GET /manutencoes/<id>` | `{ "manutencao": {...} }` |
| `POST /manutencoes` | `{ "equipamento_id", "descricao_problema", "usuario_responsavel_id"?, "observacoes"? }` → **201** |
| `PATCH /manutencoes/<id>/finalizar` | `{ "solucao", "estado_conservacao"?, "observacoes"? }` |

- Abrir a manutenção coloca o equipamento em `manutencao`. Só pode haver
  uma manutenção aberta por equipamento.
- **Equipamento emprestado não recebe manutenção** (400): registre a
  devolução como `danificado`, que abre a manutenção automaticamente.
  Ela também é aberta sozinha quando um equipamento é cadastrado ou
  editado com conservação `danificado`.
- **Finalizar** devolve o equipamento a `disponivel` com a conservação
  informada em `estado_conservacao`: `novo`, `bom` (padrão) ou
  `regular`.
- Enquanto houver manutenção aberta, editar o equipamento não muda a
  conservação (400): ela é atualizada ao finalizar.

---

## 12. Histórico de movimentações (equipe)

> Responde **sem embrulho**: a listagem é um array e os demais, o
> próprio objeto.

```json
[
  {
    "id": 31,
    "equipamento_id": 3,
    "equipamento_nome": "Notebook Dell Latitude",
    "usuario_id": "1b9e7d2c-5f4a-4e3b-9c8d-7e6f5a4b3c2d",
    "usuario_nome": "Operador",
    "emprestimo_id": 5,
    "tipo_movimentacao": "emprestimo",
    "data_movimentacao": "2026-10-21T12:00:00+00:00",
    "descricao": "Equipamento emprestado."
  }
]
```

| Método e rota | Descrição |
|---|---|
| `GET /historico` | Lista, mais recentes primeiro. Com `?equipamento_id=7`, só a linha do tempo desse equipamento |
| `GET /historico/<id>` | Um registro |
| `POST /historico` | `{ "equipamento_id", "tipo_movimentacao", "emprestimo_id"?, "descricao"? }` → **201** |

- O usuário do registro é sempre **quem está logado** (`usuario_id`
  enviado no corpo é ignorado). O mesmo vale para o responsável de
  empréstimos, devoluções, manutenções e reservas feitas pela equipe.
- O backend registra sozinho estes tipos:

| `tipo_movimentacao` | Quando |
|---|---|
| `emprestimo` | Empréstimo ou retirada de reserva |
| `devolucao` | Devolução de um item |
| `manutencao` | Manutenção aberta (manual ou automática, ao devolver ou cadastrar danificado) |
| `manutencao_concluida` | Manutenção finalizada (a descrição traz a solução e o estado final) |
| `manutencao_cancelada` | Manutenção cancelada pela baixa |
| `cobranca` | Cobrança de devolução enviada por e-mail pela equipe |
| `baixa` | Equipamento retirado do patrimônio |

---

## 13. Gestão da equipe (somente admin)

Objeto: `{ "id", "nome", "email", "papel", "ativo", "solicitante_id", "criado_em", "deve_trocar_senha" }`

`deve_trocar_senha: true` indica quem ainda não fez o primeiro acesso.

| Método e rota | Corpo / resposta |
|---|---|
| `GET /usuarios` | `{ "usuarios": [...] }` (todas as contas) |
| `GET /usuarios/<id>` | `{ "usuario": {...} }` |
| `POST /usuarios` | `{ "nome", "email", "papel": "admin" \| "operador" }` → **201** |
| `PATCH /usuarios/<id>/papel` | `{ "papel": "admin" \| "operador" }` → `{ "mensagem", "usuario" }` (ver abaixo) |
| `PATCH /usuarios/<id>/reenviar-senha` | Gera e envia uma **nova senha provisória** (24 h). Recusado (400) na própria conta |
| `PATCH /usuarios/<id>/desativar` | Não permite desativar a própria conta nem o último administrador |
| `PATCH /usuarios/<id>/reativar` | Recusado (400) se a conta já estiver ativa ou se o solicitante dela estiver desativado |

Troca de perfil (`PATCH /usuarios/<id>/papel`), erros em `{ "erro" }`:

| Status | Quando |
|---|---|
| 400 | Papel inválido (traz `"campo": "papel"`) ou corpo que não é JSON |
| 403 | Quem chama não é admin, é a própria conta ou o alvo é a conta master |
| 404 | Usuário inexistente |
| 409 | Conta inativa, conta de aluno/professor ou último administrador ativo |

A pessoa afetada é desconectada (401 na próxima chamada) e entra de novo
já com o perfil novo. A troca sai no log do serviço (`perfil alterado`).

O admin **não define a senha**: a pessoa recebe a senha provisória por
e-mail e cria a própria no primeiro acesso.

Resposta de `POST /usuarios` e `reenviar-senha`:

```json
{
  "mensagem": "Usuário cadastrado. A senha provisória foi enviada por e-mail.",
  "email_enviado": true,
  "usuario": { "...": "objeto usuário" }
}
```

A senha provisória **nunca** vem na resposta. Se o e-mail falhar
(`"email_enviado": false`), mostre o aviso da `mensagem`: o admin corrige
o serviço de e-mail e usa **reenviar-senha**.

Use **reenviar-senha** quando a senha provisória expirar, o e-mail não
chegar ou alguém esquecer a senha: a senha anterior deixa de valer e a
pessoa precisará criar uma nova no próximo acesso. Na **própria conta**
o reenvio é recusado: ele trancaria o admin para fora até abrir o
e-mail. Para a própria senha, use "Alterar senha" ou "Esqueci minha
senha".

---

## 13.1 Solicitações de acesso (somente admin)

Objeto:

```json
{
  "id": "6d1f0c3e-2a4b-4c5d-8e9f-0a1b2c3d4e5f",
  "nome": "Ana Beatriz Lima",
  "email": "ana@escola.edu.br",
  "tipo": "aluno",
  "matricula": "2024001",
  "mensagem": "Sou do 3º semestre de Informática",
  "status": "pendente",
  "criado_em": "2026-10-29T12:00:00+00:00",
  "analisado_por": null,
  "analisado_por_nome": null,
  "analisado_em": null,
  "motivo_recusa": null,
  "justificativa": null,
  "usuario_id": null
}
```

`status`: `pendente` → `aprovada` | `recusada`.

| Método e rota | Corpo / resposta |
|---|---|
| `GET /solicitacoes-acesso?status=pendente` | `{ "solicitacoes": [...] }` (pendentes primeiro; `status` opcional: `pendente`, `aprovada`, `recusada`) |
| `GET /solicitacoes-acesso/<id>` | `{ "solicitacao": {...} }` |
| `POST /solicitacoes-acesso/<id>/aprovar` | corpo opcional (abaixo) → `{ "mensagem", "email_enviado", "solicitacao", "usuario" }` |
| `POST /solicitacoes-acesso/<id>/recusar` | `{ "motivo" }` (**obrigatório**) → `{ "mensagem", "solicitacao" }` |

**Auditoria:** cada solicitação analisada traz quem analisou
(`analisado_por`, `analisado_por_nome`), quando (`analisado_em`) e por quê
(`justificativa`). Na aprovação, `justificativa` é opcional (até 500
caracteres); na recusa, o `motivo` é obrigatório e é gravado também em
`justificativa`. Use `GET /solicitacoes-acesso` (sem filtro, ou com
`?status=aprovada` / `recusada`) para a tela de auditoria. Requer a
migração `002_justificativa_solicitacoes.sql`.

**Aprovar** cria a conta e **envia o e-mail com a senha provisória
automaticamente**. O corpo é opcional e serve para o admin confirmar
ou corrigir os dados:

```json
{ "tipo": "aluno", "nome": "Ana Beatriz Lima", "matricula": "2024001", "setor": "Informática", "telefone": "(77) 99999-0000", "justificativa": "Aluna do curso de Informática" }
```

- `tipo` é obrigatório se o pedido veio sem ele.
- Se já existir um **solicitante ativo com o mesmo e-mail** (cadastrado
  pela equipe), a conta é **vinculada** a ele. Para vincular a outro
  solicitante, envie `"solicitante_id"`.
- Se não existir, o solicitante é **criado** com os dados do pedido.
- Se o e-mail falhar (`"email_enviado": false`), a conta é criada mesmo
  assim, sem a senha na resposta: depois de corrigir o envio, use
  `PATCH /usuarios/<id>/reenviar-senha`.
- Erros (400): solicitação já analisada, e-mail que já tem conta,
  solicitante de tipo sem conta (servidor, técnico, externo).

**Recusar** não envia e-mail. Depois de recusada, a pessoa pode pedir
de novo.

---

## 14. Teste rápido

```bash
curl https://elocampus-backend.iqxn2g.easypanel.host/api/health
# {"sistema":"ELO Campus","status":"ok"}
```

## 15. Monitoramento

| Rota | O que confere | Resposta |
|---|---|---|
| `GET /api/health` | Só se a API responde (não toca no banco) | **200** `{"status":"ok"}` |
| `GET /api/monitor` | API, conexão com o banco, as 11 tabelas, variáveis obrigatórias e o n8n (`/healthz`) | **200** `ok` ou `degradado`; **503** `falha` |

`status` do `/api/monitor`:
- `ok`: tudo funcionando;
- `degradado`: o sistema funciona, mas o n8n não respondeu (e-mails não saem);
- `falha`: banco, tabela ou configuração obrigatória com problema.

```json
{ "status": "ok", "sistema": "ELO Campus", "verificado_em": "2026-10-30T17:17:29+00:00" }
```

Com a chave do monitoramento (variável `MONITOR_TOKEN` no backend),
enviada no cabeçalho `X-Monitor-Token` ou em `?token=`, a resposta traz
também `verificacoes`, com o tempo e o erro de cada parte. Sem a chave,
os detalhes internos não aparecem. Não é preciso login.

**Saber o que falhou:**
- `resumo` (em todas as respostas): uma linha com o que caiu, a falha
  mais grave primeiro: `SISTEMA OK`, `FALHA: banco (ConnectionTimeout)`,
  `FALHA: tabela reservas`, `DEGRADADO: n8n (ConnectionError)`. O tipo
  do erro entre parênteses só aparece com a chave.
- `?formato=texto`: devolve só essa linha, em texto puro, para o Uptime
  Kuma copiar na mensagem do alerta (monitor de palavra-chave
  `SISTEMA OK`, aceitando os códigos 200-299 e 503).
- `GET /api/monitor/<parte>`, com `banco`, `tabelas`, `configuracao` ou
  `n8n`: confere só aquela parte (200 ou 503). Com um monitor por parte,
  o nome do monitor no alerta já diz o que caiu.

## 16. Lembretes de devolução (automação do n8n)

`POST /api/lembretes/processar`, chamado pelo n8n **de hora em hora**
(workflow `n8n/lembretes-devolucao.json`). Exige a chave das automações
no cabeçalho `X-Monitor-Token` (a mesma `MONITOR_TOKEN` do
monitoramento); sem ela, 401.

- **Véspera:** 24 h antes do prazo, uma vez, para empréstimos de mais
  de 1 dia.
- **Atraso:** a cada 24 h até a devolução, com cópia para quem
  registrou o empréstimo (exceto se for admin, que já recebe o alerta
  abaixo).
- **Alerta para a administração** (`tipo: "atraso_admin"`): junto com cada
  aviso de atraso, um e-mail para todos os admins ativos, com os itens, os
  dados de contato da pessoa, o prazo, os dias de atraso e quem registrou
  o empréstimo. O workflow do n8n envia igual aos outros, sem mudança.
- Quem não tem e-mail no cadastro fica de fora. Cada lembrete é marcado
  ao ser entregue: chamar de novo não repete.
- `?simular=true` mostra o que seria enviado, sem marcar (para testes).

**200**

```json
{
  "total": 1,
  "simulacao": false,
  "lembretes": [
    {
      "tipo": "atraso",
      "emprestimo_id": 5,
      "para": "ana@escola.edu.br",
      "copia": "operador@escola.edu.br",
      "destinatarios": "ana@escola.edu.br, operador@escola.edu.br",
      "itens_texto": "Notebook 3 (NB-3), Notebook 4 (NB-4)",
      "data_prevista_formatada": "28/10/2026 às 18:00",
      "dias_atraso": 2,
      "assunto": "ELO Campus - devolução atrasada (há 2 dias)",
      "mensagem_html": "<div>…</div>"
    }
  ]
}
```

O n8n só envia: **To** = `destinatarios`, **Subject** = `assunto`,
**Message (HTML)** = `mensagem_html`.

## 17. Relatórios

As datas são dias completos no horário de Brasília, no formato
`AAAA-MM-DD`. Sem datas, vale os últimos 7 dias, contando hoje. O período
máximo é de 366 dias.

| Método e rota | Quem | Resposta |
|---|---|---|
| `GET /relatorios/resumo?inicio=&fim=` | admin, operador | Números do período e situação atual |
| `GET /relatorios/atrasados` | admin, operador | `{ "atrasados": [...] }`, os mais antigos primeiro |
| `GET /relatorios/mais-emprestados?inicio=&fim=&limite=` | admin, operador | `{ "periodo", "equipamentos": [...] }` (`limite` de 1 a 100; padrão 10) |
| `GET /relatorios/manutencoes` | admin, operador | `{ "manutencoes": [...] }`, as que estão em aberto |
| `GET /relatorios/semanal` | n8n, com a chave `X-Monitor-Token` | Tudo acima, com o e-mail pronto |

**`GET /relatorios/resumo` → 200**

```json
{
  "periodo": { "inicio": "2026-10-28", "fim": "2026-11-03" },
  "no_periodo": {
    "emprestimos": 3,
    "itens_emprestados": 4,
    "itens_devolvidos": 3,
    "itens_devolvidos_danificados": 1,
    "manutencoes_abertas": 1,
    "manutencoes_concluidas": 0,
    "reservas_criadas": 2
  },
  "agora": {
    "equipamentos": { "total": 5, "disponiveis": 2, "emprestados": 1, "atrasados": 1, "manutencao": 1, "inativos": 0 },
    "reservas_pendentes": 1,
    "manutencoes_em_aberto": 1,
    "solicitacoes_acesso_pendentes": 0
  }
}
```

**`GET /relatorios/semanal`** cobre os 7 dias completos anteriores ao dia
da chamada. Além dos campos do resumo, traz `atrasados`,
`mais_emprestados`, `manutencoes_em_aberto`, `assunto` e `mensagem_html`.
Não grava nada: pode ser chamada quantas vezes for preciso. Sem a chave,
401; sem `MONITOR_TOKEN` no backend, 503.

Dúvidas ou rotas novas: falar com a equipe do backend.

## 18. Administração (somente admin master)

`POST /api/administracao/zerar-dados` — **apaga de vez** todos os
equipamentos, reservas, empréstimos, manutenções e o histórico, e recomeça
a numeração. Contas, solicitantes, categorias e solicitações de acesso
ficam. **Não há como desfazer**: faça um backup antes.

Corpo obrigatório, para evitar clique por engano:

```json
{ "confirmacao": "ZERAR DADOS" }
```

- **200** `{ "mensagem", "apagados": { "equipamentos": 12, "emprestimos": 30, ... } }`
  (quantos registros cada tabela tinha)
- **400**: confirmação diferente de `ZERAR DADOS`.
- **403**: quem chamou não é o admin master.


## 19. Documentos

Arquivos de equipamentos, empréstimos e solicitantes (comprovantes, fotos,
notas fiscais, termos). O arquivo fica no armazenamento (MinIO/S3); o
navegador nunca recebe credenciais dele. Contrato combinado com o front em
`docs/CONTRATO-DOCUMENTOS-E-TERMOS.md` (repositório do front).

| Método e rota | Quem | Descrição |
|---|---|---|
| `GET /documentos?tipo_registro=&registro_id=` | logado | `{ "documentos": [...] }` |
| `POST /documentos` | admin, operador | `multipart/form-data` → **201** `{ "mensagem", "documento" }` |
| `GET /documentos/<id>` | logado | `{ "documento": {...} }` |
| `GET /documentos/<id>/arquivo?t=<código>` | link temporário | O arquivo (PDF ou imagem) |

- `tipo_registro`: `emprestimo`, `equipamento` ou `solicitante`.
  `registro_id` é numérico para os dois primeiros e o UUID em texto para o
  solicitante.
- **Corpo do POST:** `tipo_registro`, `registro_id`, `tipo_documento`
  (`termo_responsabilidade`, `comprovante`, `fotografia`, `nota_fiscal` ou
  `outro`), `descricao` (opcional) e `arquivo`.
- **Aceita:** PDF, JPG, PNG e WEBP, conferidos **pelo conteúdo** (o tipo que o
  navegador declara não vale). Limite de 10 MB (`DOCUMENTO_MAX_BYTES`).
  **Imagens são comprimidas** (até 600 KB, maior lado 1800 px); PDF é
  guardado como veio.
- **Quem vê:** a equipe vê tudo. Aluno e professor veem só documentos do
  **próprio empréstimo** e do **próprio cadastro**; de equipamento, nenhum.
  Só a equipe envia.
- **Objeto documento:** `id`, `tipo_registro`, `registro_id`,
  `tipo_documento`, `descricao`, `nome`, `content_type`, `tamanho`,
  `tamanho_formatado`, `criado_em`, `url` (visualizar) e `download_url`.
  As duas URLs são **temporárias (10 minutos)**: servem para `<a>`, `<img>` e
  `<iframe>`, que não enviam o token de login. Recarregar a lista gera links
  novos.
- **Erros** (`{ "erro" }`): 401 sem login, 403 sem permissão, 404 registro ou
  documento inexistente (ou link inválido/vencido), 422 dado ou arquivo
  inválido, 503 armazenamento fora do ar ou não configurado.

---

## 20. Termos de responsabilidade

Um termo por empréstimo. **Desligado por padrão:** só funciona com
`TERMOS_ATIVOS=true` **e** o armazenamento configurado.

### Assinatura desenhada na retirada (caminho principal)

A pessoa assina **desenhando** num quadro na tela, na hora da retirada, na
frente do funcionário. Com os termos ligados, a assinatura é **obrigatória**:
sem ela, nada é registrado.

- **Empréstimo:** `POST /emprestimos` recebe também `assinatura` (imagem PNG
  em data URL, `data:image/png;base64,...`).
- **Reserva:** `POST /reservas/<id>/retirar` ("Entregar agora") recebe o mesmo
  campo `assinatura` no corpo.
- O empréstimo, o termo assinado e o arquivo PDF são gravados **na mesma
  transação**: se o armazenamento falhar, o empréstimo também não é gravado
  (503). A pessoa recebe a cópia por e-mail.
- **A imagem é conferida no servidor:** só PNG, até 600 KB, não pode estar em
  branco nem ser só um pontinho (traço claro que some no fundo branco também
  é recusado). É recortada e comprimida. Erro: **422** com
  `{ "erro", "campo": "assinatura" }`.
- Com os termos **desligados**, o campo `assinatura` é ignorado e o
  empréstimo funciona como sempre.
- O PDF segue o **modelo do termo da UFOB** (cabeçalho com logotipo, dados do
  responsável, tabela de equipamentos, cláusulas, assinatura desenhada, "Entregue
  por", local e data, **código de verificação**). Cada campo vem de:

  | Campo do modelo | De onde vem |
  |---|---|
  | Termo nº | `ano-00000` com o número do empréstimo (ex.: `2026-00042`) |
  | Empréstimo nº | Número do empréstimo |
  | Nome, E-mail | Cadastro do solicitante |
  | Vínculo / Setor | `tipo` do cadastro (Discente, Docente, Servidor, Técnico, Externo) e `setor` |
  | Equipamento, Nº de patrimônio | Cada item do empréstimo (uma linha por item) |
  | Acessórios | Observação do item na retirada; `-` quando não há (hoje a tela não pergunta) |
  | Retirada, Devolução prevista | Datas do empréstimo |
  | Assinatura | O desenho enviado |
  | Entregue por | Funcionário logado que registrou (também em `documentos.criado_por`) |
  | Local e data | `Lapa-BA` e a hora da assinatura |
  | Código de verificação | Calculado do termo, do empréstimo e do instante da assinatura; também vem em `termo.codigo_verificacao` |

### Plano B: assinatura por link de e-mail

| Método e rota | Quem | Descrição |
|---|---|---|
| `GET /emprestimos/<id>/termo` | equipe ou o dono | `{ "termo": {...} }`, ou `{ "termo": null }` se o empréstimo ainda não tem termo |
| `POST /emprestimos/<id>/termo/gerar` | admin, operador | Gera de forma idempotente (para empréstimos feitos antes dos termos) |
| `POST /emprestimos/<id>/termo/enviar-assinatura` | admin, operador | Novo link, enviado por e-mail → `{ "mensagem", "email_enviado", "termo" }`, com `termo.link_assinatura` |
| `GET /termos/modelo` | logado | `{ "ativos", "titulo", "versao", "introducao", "clausulas", "aceite" }`: o texto para mostrar **antes** de a pessoa assinar e se os termos estão ligados (desligados, a tela não pede assinatura) |
| `GET /termos/assinatura/<token>` | público | Dados para a página do link |
| `POST /termos/assinatura/<token>/assinar` | público | Corpo `{ "concorda": true }` → `{ "termo" }` |
| `GET /termos/assinatura/<token>/documento` | público | O PDF do termo |

- **Página pública:** `pages/termo-assinatura.html?token=<token>` (front). O
  e-mail leva a ela.
- **Objeto termo:** `id`, `status`, `emprestimo_id`, `solicitante_nome`,
  `equipamento_nome`, `equipamentos`, `gerado_em`, `atualizado_em`,
  `expira_em`, `enviado_em`, `assinado_em`, `assinado_nome`, `texto_versao`,
  `url` e, só na resposta de `enviar-assinatura`, `link_assinatura`.
- **`status`:** `pendente` (criado, link ainda não enviado),
  `aguardando_assinatura` (link enviado), `assinado`, `expirado` e `cancelado`.
- **`url`:** antes de assinar, o PDF de conferência (gerado na hora); depois,
  o PDF assinado, que também aparece como documento do empréstimo
  (`tipo_documento: termo_responsabilidade`).
- **Assinatura:** o corpo mínimo é `{ "concorda": true }`. Opcionalmente
  `nome` (fica registrado como quem assinou), `matricula` (conferida com o
  cadastro; se não bater, 422) e `assinatura` (o desenho, no mesmo formato
  acima). O PDF assinado traz nome, data, hora e IP, e
  o hash do arquivo fica no banco. Quem assina recebe a cópia por e-mail.
- **Link:** o código é aleatório (256 bits), vale `TERMO_VALIDADE_HORAS`
  (padrão 72) e **só o hash dele é gravado**. `enviar-assinatura` troca o
  código: o anterior deixa de valer. O código vai no caminho da URL
  (combinado com o front), por isso o registro de acessos o esconde
  (`/api/termos/assinatura/***`). Tentativas de assinatura que falham são
  limitadas por IP.
- **Erros:** 404 link inválido, 409 já assinado, expirado ou cancelado (ou
  termos desligados, nas rotas da equipe), 422 dado inválido, 429 tentativas
  demais, 403 sem permissão, 503 armazenamento fora do ar (a assinatura não é
  gravada).
- **Sem e-mail no cadastro** ou envio que falhou: `email_enviado` vem
  `false` e `termo.link_assinatura` permite à equipe entregar o link
  pessoalmente.
