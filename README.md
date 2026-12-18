# Meu App Delivery

Plataforma de marketplace e delivery sob demanda estruturada em três ecossistemas conectados: **App do Cliente**, **App do Parceiro (Restaurante/Entregador)** e **Painel Administrativo Web**.

---

## 1. Stack Tecnológica e Arquitetura (MVP)

Para acelerar o desenvolvimento local, manter baixo custo e garantir facilidade de migração futura para produção em nuvem, o projeto utiliza a seguinte arquitetura:

* **Backend / API:** Python 3.11+ com **FastAPI** (alta performance assíncrona, validação nativa com Pydantic e documentação automática via Swagger UI).
* **Banco de Dados Local:** **SQLite** integrado via **SQLAlchemy ORM** (arquivo local `delivery.db` sem necessidade de servidor externo no MVP, com estrutura pronta para migração futura para PostgreSQL).
* **Tarefas Agendadas / Background:** `BackgroundTasks` nativo do FastAPI (para eventos simples no MVP) com evolução prevista para Redis/Celery.
* **Geolocalização (MVP):** Cálculo de distância por coordenadas (latitude/longitude) utilizando a Fórmula de Haversine diretamente na camada de serviço Python.

---

## 2. Estrutura de Diretórios

```text
meu-app-delivery/
├── backend/
│   ├── app/
│   │   ├── main.py          # Ponto de entrada da API FastAPI e rotas
│   │   ├── database.py      # Configuração da engine e sessão do SQLite
│   │   ├── models.py        # Modelos das tabelas (SQLAlchemy)
│   │   ├── schemas.py       # Esquemas de entrada/saída e validação (Pydantic)
│   │   └── services/        # Regras de negócio isoladas (cálculo de raio, pedidos, etc.)
│   └── requirements.txt     # Dependências do projeto Python
├── docs/                    # Diagramas de fluxo (User Flow) e modelagem de dados (DER)
├── .gitignore               # Ignora ambiente virtual (.venv), __pycache__ e banco local (*.db)
└── README.md                # Documentação de produto, regras de negócio e backlog
```

---

## 3. Regras de Negócio

* **Ciclo de Vida do Pedido:** Visibilidade restrita por raio (5 a 10 km), bloqueio de saldo no checkout, SLA rígido de aceite pelo restaurante (5 a 10 min), sincronia de preparo com busca de entregador e validação de entrega via código PIN de 4 dígitos.
* **Modelos de Logística:** Suporte a entrega própria do restaurante (*Marketplace*) e entrega via frota da plataforma (*Full*).
* **Fluxo Financeiro (Split):** Retenção de comissão pela plataforma (ex: 12% Marketplace / 27% Full) e repasse automático/programado para restaurante e entregador (taxa base + adicional por km).
* **Matchmaking:** Despacho por proximidade e modal adequado (bicicleta para curtas distâncias, moto para longas), com fila de aceite temporizada e tarifa dinâmica.
* **Exceções:** Cancelamento gratuito antes do início do preparo, protocolo de espera para cliente ausente (10 min) e reenvio automático em caso de imprevistos na rota.

---

## 4. Escopo do MVP (Matriz MoSCoW)

| Prioridade | Funcionalidades |
| :--- | :--- |
| **Must have (Deve ter)** | Cadastro de usuário/restaurante, vitrine por raio, carrinho/checkout, pagamento básico, entrega própria do restaurante e cancelamento antes do preparo. |
| **Should have (Deveria ter)** | SLA de aceite com cancelamento automático, código PIN de entrega, logística Full, split de pagamento e fila de aceite do entregador. |
| **Could have (Poderia ter)** | Sincronia automática de preparo com despacho, protocolo de cliente ausente, cupons e avaliações. |
| **Won't have (Não terá agora)** | Rastreamento em tempo real no mapa (WebSockets), tarifa dinâmica por clima/demanda, chat in-app e tratamento automático de acidente na rota. |

---

## 5. Backlog de Histórias de Usuário

### Épico 1: Ciclo de Vida do Pedido (Caminho Feliz)

- [X] **US-01 | Vitrine de Restaurantes por Raio** `[Must have]`
  * **História:** Como cliente buscando refeições, eu quero visualizar apenas restaurantes que entregam no meu endereço atual, para que eu tenha garantia de atendimento e qualidade na entrega.
  * **Critérios de Aceite:**
    * **Dado que** o cliente informou um endereço válido (lat/long), **quando** a vitrine carregar, **então** o sistema deve listar apenas restaurantes ativos cujo raio de cobertura englobe aquele ponto.
    * **Dado que** um restaurante está fechado ou fora do raio, **então** ele não deve aceitar pedidos imediatos.
  * **Notas Técnicas (RNF):** No MVP local (SQLite), aplicar o cálculo da Fórmula de Haversine para filtrar restaurantes dentro do raio máximo configurado em menos de **200ms**.

- [X] **US-02 | Checkout com Bloqueio de Saldo** `[Must have]`
  * **História:** Como cliente finalizando um pedido, eu quero realizar o pagamento antecipado de forma segura, para que meu pedido seja enviado ao restaurante sem risco de cobrança duplicada.
  * **Critérios de Aceite:**
    * **Dado que** o cliente confirmou o carrinho, **quando** o pagamento for aprovado (ou simulado no MVP), **então** o pedido é criado no SQLite com status `"Aguardando Aceite"` e o valor fica registrado como retido.
    * **Dado que** ocorra duplo clique ou reenvio da requisição de checkout, **então** o sistema deve processar apenas uma transação.
  * **Notas Técnicas (RNF):** Exigir cabeçalho/chave de **idempotência** única por tentativa de checkout no endpoint FastAPI.

- [ ] **US-03 | SLA de Aceite com Cancelamento Automático** `[Should have]`
  * **História:** Como gerente de restaurante, eu quero receber um alerta com contagem regressiva para novos pedidos, para que eu possa aceitá-los antes que expirem.
  * **Critérios de Aceite:**
    * **Dado que** um novo pedido entrou, **quando** o painel receber o evento, **então** deve iniciar um cronômetro regressivo de 8 minutos.
    * **Dado que** o tempo zerou sem aceite, **então** o servidor altera o status para `"Cancelado por Expiração"`, dispara o estorno e registra o evento.
  * **Notas Técnicas (RNF):** Utilizar tarefa assíncrona em background no Python para monitorar a expiração do timestamp `created_at` independentemente do cliente web.

- [ ] **US-04 | Sincronia de Preparo e Busca de Entregador** `[Could have]`
  * **História:** Como operador logístico, eu quero que a busca por entregador inicie apenas perto do fim do preparo, para evitar tempo ocioso do entregador na loja.
  * **Critérios de Aceite:**
    * **Dado que** o restaurante informou 30 min de preparo e o deslocamento médio até a loja é de 10 min, **quando** passarem 20 min do aceite, **então** o sistema aciona o despacho automaticamente.
  * **Notas Técnicas (RNF):** Disparo orientado a eventos internos entre o serviço de pedidos e o serviço de logística com latência inferior a **1 segundo**.

- [ ] **US-05 | Confirmação de Entrega via Código PIN** `[Should have]`
  * **História:** Como entregador parceiro, eu quero validar um código de 4 dígitos do cliente ao entregar, para comprovar a entrega e liberar meu repasse.
  * **Critérios de Aceite:**
    * **Dado que** o pedido saiu para entrega, **quando** o cliente consultar o pedido, **então** visualizará seu código de 4 dígitos em destaque.
    * **Dado que** o entregador enviou o código correto na rota de finalização, **então** o status muda para `"Concluído"` e o repasse é liberado.
  * **Notas Técnicas (RNF):** Limitar tentativas consecutivas incorretas por pedido e validar proximidade de coordenadas (máximo **100 metros** do endereço de entrega).

---

### Épico 2: Modelos de Logística

- [ ] **US-06 | Entrega pela Plataforma (Logística Full)** `[Should have]`
  * **História:** Como cliente pedindo em um restaurante sem frota própria, eu quero que a plataforma calcule a taxa de entrega por distância e atribua um entregador parceiro, para que eu receba meu pedido em casa.
  * **Critérios de Aceite:**
    * **Dado que** o restaurante opera no modelo *Full*, **quando** o cliente selecionar o endereço de entrega, **então** o sistema calcula a taxa com base na distância e inclui no total do carrinho.
    * **Dado que** o pedido foi pago e aceito, **então** o sistema envia a corrida para a fila de entregadores da plataforma.
  * **Notas Técnicas (RNF):** Calcular distância via Haversine no MVP local e estruturar interface desacoplada para futura integração com OSRM/Google Maps.

- [X] **US-07 | Entrega Própria do Restaurante (Marketplace)** `[Must have]`
  * **História:** Como dono de restaurante com motoboys próprios, eu quero definir minha própria taxa de entrega e gerenciar o envio sem depender de entregadores do app, para manter minha operação atual.
  * **Critérios de Aceite:**
    * **Dado que** o restaurante está configurado como *Marketplace*, **quando** o cliente fechar o pedido, **então** o sistema aplica a taxa fixa cadastrada pelo restaurante.
    * **Dado que** o pedido ficou pronto, **quando** o restaurante acionar `"Saiu para entrega"`, **então** o status atualiza no banco sem acionar a fila de entregadores da plataforma.
  * **Notas Técnicas (RNF):** Manter campo booleano/enum `logistics_type` (`MARKETPLACE` | `FULL`) na tabela de restaurantes e pedidos.

---

### Épico 3: Fluxo Financeiro (Split de Pagamento)

- [ ] **US-08 | Split Automático e Comissão da Plataforma** `[Should have]`
  * **História:** Como administrador da plataforma, eu quero que o pagamento do cliente seja dividido automaticamente entre a plataforma, o restaurante e o entregador, para evitar repasses manuais e erros contábeis.
  * **Critérios de Aceite:**
    * **Dado que** um pedido foi concluído no modelo *Marketplace*, **então** o sistema retém 12% sobre os itens e credita o saldo líquido + taxa de entrega ao restaurante.
    * **Dado que** um pedido foi concluído no modelo *Full*, **então** o sistema retém 27% sobre os itens, credita o líquido ao restaurante e credita o valor da rota ao entregador.
  * **Notas Técnicas (RNF):** Registrar cada movimentação financeira como linhas imutáveis de crédito/débito em uma tabela de razão contábil (`ledger_entries`).

- [ ] **US-09 | Cálculo de Repasse do Entregador** `[Should have]`
  * **História:** Como entregador parceiro, eu quero que o valor da minha corrida seja calculado com uma taxa mínima fixa mais adicional por quilômetro, para que corridas longas sejam remuneradas de forma justa.
  * **Critérios de Aceite:**
    * **Dado que** uma rota tem 4 km de distância total, **quando** a oferta for gerada, **então** o sistema deve somar a taxa base (ex: R$ 5,00) + (4 km × valor por km) e exibir o valor líquido antes do aceite.
  * **Notas Técnicas (RNF):** Utilizar o tipo `Decimal` do Python (`decimal.Decimal`) e colunas `Numeric(10, 2)` no SQLAlchemy para evitar erros de arredondamento de ponto flutuante.

---

### Épico 4: Algoritmo de Despacho (Matchmaking)

- [ ] **US-10 | Busca de Entregador por Proximidade e Modal** `[Should have]`
  * **História:** Como operador logístico, eu quero que o sistema ofereça o pedido ao entregador livre mais próximo e com veículo compatível, para otimizar o tempo de coleta.
  * **Critérios de Aceite:**
    * **Dado que** um pedido precisa de entregador, **quando** o despacho iniciar, **então** o sistema filtra entregadores online num raio crescente a partir do restaurante, priorizando bicicletas para rotas curtas (até 3 km) e motos para rotas maiores.
  * **Notas Técnicas (RNF):** Consultar entregadores com status `ONLINE` e `AVAILABLE` no SQLite ordenados pela menor distância calculada até o restaurante.

- [ ] **US-11 | Janela de Aceite e Escalonamento na Fila** `[Should have]`
  * **História:** Como entregador online, eu quero visualizar o valor e a distância da entrega com um tempo limite para aceitar, para decidir se a corrida vale a pena sem travar a fila caso eu não possa ir.
  * **Critérios de Aceite:**
    * **Dado que** o entregador recebeu uma oferta, **quando** passarem 30 segundos sem resposta ou ele recusar, **então** a oferta expira para ele e é enviada imediatamente ao próximo entregador da fila.
  * **Notas Técnicas (RNF):** Garantir transação atômica no SQLite (`WITH IMMEDIATE` / lock de linha) no endpoint de aceite para impedir que dois entregadores aceitem a mesma corrida.

- [ ] **US-12 | Tarifa Dinâmica por Alta Demanda ou Clima** `[Won't have]`
  * **História:** Como administrador da plataforma, eu quero aplicar um multiplicador no valor das entregas em horários de pico ou chuva, para incentivar mais entregadores a ficarem online.
  * **Critérios de Aceite:**
    * **Dado que** a proporção de pedidos abertos por entregador disponível ultrapassou o limite configurado, **então** o sistema aplica um multiplicador (ex: 1.3x) na taxa de entrega e no repasse do entregador.
  * **Notas Técnicas (RNF):** Recalcular o fator dinâmico por zona geográfica em intervalos periódicos via rotina em background.

---

### Épico 5: Regras de Exceção e Cancelamento

- [ ] **US-13 | Cancelamento Gratuito Antes do Preparo** `[Must have]`
  * **História:** Como cliente que mudou de ideia ou errou o endereço, eu quero cancelar o pedido pelo aplicativo sem custo antes de o restaurante iniciar o preparo, para receber meu estorno rapidamente.
  * **Critérios de Aceite:**
    * **Dado que** o status do pedido ainda é `"Aguardando Aceite"`, **quando** o cliente acionar `"Cancelar Pedido"`, **então** o pedido é cancelado na hora e o estorno integral é registrado.
    * **Dado que** o status já mudou para `"Em Preparo"`, **então** o cancelamento direto é bloqueado pela API (retornando HTTP 400/409).
  * **Notas Técnicas (RNF):** Validar o estado atual do pedido dentro de uma transação do banco de dados antes de efetivar o cancelamento.

- [ ] **US-14 | Protocolo de Cliente Ausente na Entrega** `[Could have]`
  * **História:** Como entregador no local de entrega, eu quero registrar que o cliente não atende e iniciar um cronômetro oficial de espera, para não ficar preso no endereço sem receber pela corrida.
  * **Critérios de Aceite:**
    * **Dado que** o entregador está a menos de 100m do destino e acionou `"Cliente não responde"`, **quando** passarem 10 minutos, **então** o sistema libera o entregador para finalizar a corrida, credita seu pagamento e encerra o pedido sem reembolso ao cliente.
  * **Notas Técnicas (RNF):** Registrar *timestamps* e coordenadas GPS do acionamento na tabela de eventos do pedido para auditoria.

- [ ] **US-15 | Tratamento de Imprevistos na Rota** `[Won't have]`
  * **História:** Como entregador que sofreu falha mecânica ou acidente durante a entrega, eu quero acionar um botão de emergência na rota, para que a plataforma envie outro entregador e refaça o pedido sem prejudicar o cliente.
  * **Critérios de Aceite:**
    * **Dado que** o entregador acionou `"Problemas na rota"`, **então** a corrida atual é encerrada, um novo pedido de reposição é gerado automaticamente para o restaurante (custeado pela plataforma) e um novo entregador é despachado.
  * **Notas Técnicas (RNF):** Criar flag de custo operacional no *ledger* financeiro vinculada ao ID do pedido original.

---

## 6. Como Rodar Localmente (Em breve)

```bash
# 1. Criar e ativar ambiente virtual
python -m venv .venv
source .venv/bin/activate  # Linux/Mac
# .venv\Scripts\activate   # Windows

# 2. Instalar dependências
pip install -r backend/requirements.txt

# 3. Iniciar servidor FastAPI
uvicorn app.main:app --reload --app-dir backend
```
