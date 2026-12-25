# BYTEHUB — YOUR SOFTWARE. YOUR SPACE.

## Colocar no ar na Vercel
A Vercel não guarda arquivos nem banco de dados. Por isso são 3 serviços: **Vercel** (site), **Turso** (banco) e **Cloudflare R2** (arquivos).
Consulte os preços e limites atuais de cada um. O plano Hobby da Vercel é só para uso pessoal, não comercial.

### 1. Banco (turso.tech)
Crie um banco. Copie a **URL** (`libsql://...`) e crie um **token** de leitura e escrita. As tabelas são criadas sozinhas.

### 2. Arquivos (Cloudflare → R2)
1. Crie um bucket, por exemplo `bytehub` (deixe **privado**).
2. Crie um token de API do R2 com leitura e escrita nesse bucket. Guarde o *Access Key ID*, o *Secret* e o *endpoint* (`https://SUA_CONTA.r2.cloudflarestorage.com`).
3. Em Settings → CORS Policy, cole (com o endereço do seu site, sem barra no final):
```json
[{"AllowedOrigins": ["https://SEU-SITE.vercel.app"], "AllowedMethods": ["PUT", "GET"], "AllowedHeaders": ["*"], "ExposeHeaders": ["ETag"]}]
```
4. Em Object lifecycle rules, apague objetos com prefixo `tmp/` depois de 1 dia (sobras de envios cancelados).

### 3. Vercel
Envie esta pasta para um repositório no GitHub e importe em vercel.com → *Add New Project* (ou rode `npx vercel` dentro da pasta).
Antes do deploy, em *Environment Variables*:

| Variável | Valor |
|---|---|
| `BYTEHUB_SECRET` | texto aleatório com 40+ caracteres. Não troque depois |
| `TURSO_DATABASE_URL` | URL do Turso |
| `TURSO_AUTH_TOKEN` | token do Turso |
| `BYTEHUB_S3_ENDPOINT` | endpoint do R2 |
| `BYTEHUB_S3_BUCKET` | nome do bucket |
| `BYTEHUB_S3_KEY_ID` | Access Key ID |
| `BYTEHUB_S3_SECRET` | Secret Access Key |
| `BYTEHUB_ADMIN_EMAIL` | (depois) o seu e-mail @hub.com, para virar administrador |

Se faltar alguma, o site mostra quais são em vez de abrir sem salvar.
**Administrador:** crie sua conta no site, coloque o e-mail gerado em `BYTEHUB_ADMIN_EMAIL` e faça *Redeploy*.

## Testar no seu PC (Windows)
Instale o Python 3 e abra `iniciar.bat` → http://localhost:8000. Dados ficam na pasta `data/`.
Para virar administrador: `tornar-admin.bat`. Backup local: `python manage.py backup`.

## Limites que você precisa saber
- **Tamanho:** até ~4,7 TB por arquivo e 20 arquivos por versão (`BYTEHUB_MAX_UPLOAD_MB` muda o teto). Acima de 100 MB o envio é em partes; a página precisa ficar aberta até o fim.
- **Arquivos acima de 100 MB** não são verificados pelo servidor: ficam em análise até a aprovação em `/admin`. O SHA-256 deles é calculado no navegador de quem envia.
- **Custo:** o armazenamento é cobrado pelo volume guardado. Sem limite por conta, qualquer pessoa pode encher seu bucket. Para limitar, defina `BYTEHUB_QUOTA_GB`.
- **Sobras:** arquivo enviado em partes cujo formulário não foi concluído continua no bucket (pasta `files/`).
- **Antivírus:** a Vercel não tem ClamAV. Executáveis e compactados suspeitos ficam **em análise** até você aprovar em `/admin`. A aprovação manual não garante que o arquivo é seguro. Para um site público, contrate um serviço de análise de malware (ainda não integrado).
- **Créditos:** cada projeto conta só 1 download por pessoa ou rede. Testar com duas contas na mesma internet do dono não gera créditos (é a proteção contra fraude). Use outra rede.
- **E-mails @hub.com** são só identificadores. O domínio hub.com não é seu: nunca envie mensagens para eles.
- **Antes de abrir ao público:** escreva Termos de Uso e Política de Privacidade, tenha um canal para denúncias de pirataria e um domínio próprio.

## Atualizações para programas
`GET /api/v1/projects/BH-XXXXXXXX/latest?current=1.0` e `/releases`. Exemplo pronto em `client/bytehub_updater.py` (confere SHA-256 e nunca instala sozinho).

## Organização
| Parte | Onde |
|---|---|
| Interface | `bytehub/templates`, `bytehub/static` |
| Rotas e APIs | `bytehub/views` |
| Regras de negócio | `bytehub/services.py` |
| Autenticação e segurança | `bytehub/security.py` |
| Banco | `bytehub/db.py` |
| Arquivos | `bytehub/storage.py` |

Hospedagem em servidor comum (VPS) também funciona: `Dockerfile` incluso, com ClamAV.

## Testes
`python tests/test_flows.py` e `python tests/test_vercel.py` (este usa Playwright).
