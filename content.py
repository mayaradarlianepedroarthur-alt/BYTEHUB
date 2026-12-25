"""Markdown seguro, filtros de exibição e tutoriais ilustrados."""
import time
from html import escape
from html.parser import HTMLParser
import markdown as md
from markupsafe import Markup

ALLOWED = {"p", "br", "hr", "h1", "h2", "h3", "h4", "h5", "h6", "ul", "ol", "li", "strong", "em", "del", "code", "pre",
           "blockquote", "a", "img", "table", "thead", "tbody", "tr", "th", "td"}
VOID = {"br", "hr", "img"}

class Sanitizer(HTMLParser):
    """Lista de permissões: tudo que não está nela vira texto ou some."""
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.out, self.stack, self.skip = [], [], 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style"):
            self.skip += 1
            return
        if self.skip or tag not in ALLOWED:
            return
        a = dict(attrs)
        extra = ""
        if tag == "a":
            href = (a.get("href") or "").strip()
            if href.lower().startswith(("http://", "https://", "#")) or (href.startswith("/") and not href.startswith("//")):
                extra = f' href="{escape(href)}" rel="noopener nofollow ugc" target="_blank"'
        if tag == "img":
            src = (a.get("src") or "").strip()
            if not (src.lower().startswith("https://") or src.startswith("/midia/")):
                return
            extra = f' src="{escape(src)}" alt="{escape(a.get("alt") or "")}" loading="lazy"'
        self.out.append(f"<{tag}{extra}>")
        if tag not in VOID:
            self.stack.append(tag)

    def handle_endtag(self, tag):
        if tag in ("script", "style"):
            self.skip = max(0, self.skip - 1)
        elif tag in self.stack and not self.skip:
            while self.stack:
                t = self.stack.pop()
                self.out.append(f"</{t}>")
                if t == tag:
                    break

    def handle_data(self, data):
        if not self.skip:
            self.out.append(escape(data))

def render_markdown(text):
    s = Sanitizer()
    s.feed(md.markdown(text or "", extensions=["fenced_code", "tables", "sane_lists"]))
    s.close()
    s.out += [f"</{t}>" for t in reversed(s.stack)]
    return Markup("".join(s.out))

def date(ts):
    return time.strftime("%d/%m/%Y", time.localtime(ts)) if ts else "—"

def datetime_(ts):
    return time.strftime("%d/%m/%Y %H:%M", time.localtime(ts)) if ts else "—"

def size(n):
    n = float(n or 0)
    for u in ("B", "KB", "MB", "GB"):
        if n < 1024 or u == "GB":
            return f"{n:.0f} {u}" if u == "B" else f"{n:.1f} {u}"
        n /= 1024

def illustration(step):
    """Desenha a tela do passo com uma seta apontando para onde tocar."""
    title, items, hi = step[1], step[2], step[3]
    y, parts, arrow = 52, [], ""
    for i, item in enumerate(items):
        kind, label = item[0], escape(item[2:])
        h = 56 if kind == "c" else 34
        on = i == hi
        stroke = "#39FF14" if on else "#444"
        fill = {"b": "#39FF14" if on else "#2c2c2c", "i": "#0a0a0a", "c": "#1f1f1f", "t": "none"}[kind]
        color = "#0a0a0a" if kind == "b" and on else "#fff"
        if kind != "t" or on:
            parts.append(f'<rect x="20" y="{y}" width="230" height="{h}" rx="8" fill="{fill}" stroke="{stroke}" stroke-width="{3 if on else 1}"/>')
        parts.append(f'<text x="32" y="{y + h / 2 + 5}" fill="{color}" font-size="13">{label}</text>')
        if on:
            m = y + h / 2
            arrow = (f'<path d="M338 {m}H268m0 0l12 -9m-12 9l12 9" stroke="#39FF14" stroke-width="4" fill="none" stroke-linecap="round"/>'
                     f'<text x="270" y="{m - 14}" fill="#39FF14" font-size="12" font-weight="bold">AQUI!</text>')
        y += h + 10
    H = y + 10
    return Markup(f'<svg class="illus" viewBox="0 0 350 {H}" role="img" aria-label="Desenho da tela: {escape(title)}" font-family="sans-serif">'
                  f'<rect x="4" y="4" width="262" height="{H - 8}" rx="16" fill="#141414" stroke="#555"/>'
                  f'<circle cx="22" cy="24" r="5" fill="#39FF14"/><text x="34" y="29" fill="#fff" font-size="14" font-weight="bold">{escape(title)}</text>'
                  + "".join(parts) + arrow + "</svg>")

# Cada passo: (explicação, título da tela, itens ["b:botão","i:campo","c:cartão","t:texto"], item destacado)
def S(text, screen, items, hi=0):
    return (text, screen, items, hi)

LOGIN = S("Digite seu e-mail BYTEHUB e sua senha. Depois aperte Entrar.", "Entrar", ["i:byte_hub.123456@hub.com", "i:••••••••••", "b:ENTRAR"], 2)
PANEL = S("Toque em Publicar. A BYTEHUB pede sua senha para ter certeza que é você.", "Confirme quem é você", ["i:Sua senha", "b:CONFIRMAR"], 1)

TUTORIALS = [
 ("Como criar sua primeira conta", "A conta é como a chave da sua casinha na BYTEHUB. Você não precisa de e-mail de verdade.", [
   S("Toque em Criar conta.", "BYTEHUB", ["b:CRIAR CONTA", "b:Entrar"]),
   S("Aperte o botão verde. O computador inventa um e-mail e uma senha só para você.", "Criar conta", ["t:Sem e-mail real", "b:GERAR MINHA IDENTIDADE"], 1),
   S("Pronto! Seu e-mail e sua senha aparecem na tela. Guarde os dois!", "Suas credenciais", ["c:E-mail: …@hub.com", "c:Senha: ••••••••", "b:Baixar TXT"], 2)]),
 ("Como guardar suas credenciais", "Se você perder a senha, a porta fecha para sempre. Então guarde bem!", [
   S("Aperte Copiar e cole num lugar só seu.", "Suas credenciais", ["c:E-mail e senha", "b:COPIAR CREDENCIAIS"], 1),
   S("Ou aperte Baixar TXT. Um bilhetinho vai para seu aparelho.", "Suas credenciais", ["c:E-mail e senha", "b:BAIXAR TXT"], 1),
   S("Nunca mostre a senha para ninguém. Nem para um amigo.", "Segredo", ["c:🔒 Só você sabe"])]),
 ("Como acessar a conta em outro dispositivo", "Sua conta mora no site. Ela vai junto com você para qualquer computador ou celular.", [
   S("No outro aparelho, abra o site e toque em Entrar.", "BYTEHUB", ["b:ENTRAR"]), LOGIN,
   S("Olha só: seu nome, projetos e moedas estão todos lá!", "Meu perfil", ["c:Seu nome", "c:Seus projetos", "c:Suas moedas"])]),
 ("Como personalizar seu perfil", "Seu perfil é seu quarto. Você pode decorar!", [
   S("Toque em Configurações.", "Menu", ["b:Meu perfil", "b:Configurações"], 1),
   S("Escolha uma foto e um banner (a figura grande do topo, 2560×1440 fica perfeita).", "Configurações", ["i:Escolher foto", "i:Escolher banner", "i:Sua descrição"], 1),
   S("Aperte Salvar perfil.", "Configurações", ["i:Sua descrição", "b:SALVAR PERFIL"], 1)]),
 ("Como escolher um nome", "O nome é para sempre. Trocar custa 15 moedinhas.", [
   S("Depois de criar a conta, escreva o nome que você quer.", "Escolha seu nome", ["i:Nome", "b:Ficar com esse nome"]),
   S("Marque que você entendeu que o nome é permanente.", "Escolha seu nome", ["i:Nome", "i:☑ Eu entendi", "b:Ficar com esse nome"], 1),
   S("Quer trocar depois? Vá em Configurações. Precisa ter 15 Byte Credits.", "Trocar nome", ["i:Novo nome", "b:Trocar (15 B)"], 1)]),
 ("Como criar seu primeiro projeto", "Projeto é uma coisa que você fez e quer mostrar: um jogo, um programa, um mod.", [
   S("Lá embaixo da página inicial, toque em COMEÇAR SEU PROJETO.", "Início", ["c:Projetos", "b:COMEÇAR SEU PROJETO"], 1), PANEL,
   S("Toque em Novo projeto e conte o que é.", "Painel", ["b:+ NOVO PROJETO"])]),
 ("Como enviar arquivos ZIP", "ZIP é uma mochila que guarda vários arquivos juntos.", [
   S("No seu computador, junte os arquivos numa pasta e compacte em ZIP.", "Seu computador", ["c:📁 meu_jogo", "b:Compactar em ZIP"], 1),
   S("No formulário, toque em Arquivos e escolha o ZIP.", "Novo projeto", ["i:Nome", "i:Arquivos: meu_jogo.zip", "i:Versão: 1.0"], 1),
   S("Espere a barrinha encher até o fim.", "Enviando", ["c:▓▓▓▓▓▓░░ 75%"])]),
 ("Como adicionar imagens", "Imagens ajudam as pessoas a ver como é o seu projeto.", [
   S("Escolha um ícone: a figurinha do seu projeto.", "Novo projeto", ["i:Ícone", "i:Capturas de tela"]),
   S("Escolha as fotos da tela. Pode mandar até 10.", "Novo projeto", ["i:Ícone", "i:Capturas de tela"], 1)]),
 ("Como escrever uma descrição", "Conte o que seu projeto faz, como se contasse para um amigo.", [
   S("Na descrição curta, escreva uma frase.", "Novo projeto", ["i:Um jogo de pular", "i:Descrição completa"]),
   S("No README você pode usar # para título e - para lista.", "README", ["i:# Meu jogo", "i:- Pule os buracos", "i:- Pegue moedas"])]),
 ("Como publicar um projeto", "Publicar é colocar na vitrine.", [
   S("Preencha tudo e escolha Público.", "Novo projeto", ["i:Nome", "i:Visibilidade: Público"], 1),
   S("Aperte Publicar. Se for um programa .exe, um moderador pode olhar antes.", "Novo projeto", ["b:PUBLICAR PROJETO"])]),
 ("Como deixar um projeto público", "Público quer dizer: todo mundo pode ver e baixar.", [
   S("Abra seu projeto e toque em Editar.", "Meu projeto", ["b:Editar", "b:ATUALIZAR PROJETO"]),
   S("Em Visibilidade, escolha Público e salve.", "Editar", ["i:Visibilidade: Público", "b:SALVAR"])]),
 ("Como deixar um projeto privado", "Privado é segredo: só você e quem você convidar.", [
   S("Em Editar, escolha Privado e salve.", "Editar", ["i:Visibilidade: Privado", "b:SALVAR"]),
   S("Quer que um amigo veja? Escreva o nome dele em Pessoas autorizadas.", "Editar", ["i:Nome do amigo", "b:Liberar acesso"], 1)]),
 ("Como atualizar um projeto", "Fez melhorias? Mande a versão nova!", [
   S("Abra seu projeto e toque em ATUALIZAR PROJETO.", "Meu projeto", ["b:ATUALIZAR PROJETO"]),
   S("Escolha os arquivos novos, o número da versão (2.0) e conte o que mudou.", "Atualizar", ["i:Arquivos", "i:Versão 2.0", "i:O que mudou"], 1),
   S("Aperte Publicar atualização. Quem segue você recebe um aviso.", "Atualizar", ["b:PUBLICAR ATUALIZAÇÃO"])]),
 ("Como substituir arquivos antigos", "Mandou o arquivo errado? Dá para trocar.", [
   S("Em Editar, ache a versão e o arquivo errado.", "Editar", ["c:Versão 1.0 — jogo.zip"]),
   S("Escolha o arquivo certo e aperte Substituir.", "Editar", ["i:Arquivo novo", "b:Substituir"], 1)]),
 ("Como consultar versões antigas", "As versões velhas ficam guardadas, como um álbum.", [
   S("Abra o projeto e toque na aba Versões.", "Projeto", ["b:Visão geral", "b:Versões"], 1),
   S("Escolha a versão e baixe (se o criador deixar).", "Versões", ["c:2.0 (atual)", "c:1.0 — Baixar"], 1)]),
 ("Como excluir um projeto", "Excluir apaga de verdade. Pense bem antes!", [
   S("Em Editar, vá até o final: Zona de perigo.", "Editar", ["t:Zona de perigo", "i:Sua senha", "b:Excluir projeto"], 1),
   S("Digite a senha, aperte Excluir e confirme.", "Editar", ["i:Sua senha", "b:Excluir projeto"], 1)]),
 ("Como visualizar downloads", "Download é quando alguém pega uma cópia do seu projeto.", [
   S("Toque no seu perfil.", "Menu", ["b:Meu perfil"]),
   S("O número de downloads aparece no topo e em cada cartão.", "Meu perfil", ["c:⬇ 12 downloads", "c:Meu jogo ⬇ 12"])]),
 ("Como ganhar créditos", "Quando outra pessoa baixa seu projeto público, você ganha 2 moedinhas azuis.", [
   S("Publique um projeto público.", "Novo projeto", ["b:PUBLICAR PROJETO"]),
   S("Cada pessoa nova que baixa vale 2. Baixar o seu próprio não vale, nem repetir.", "Carteira", ["c:Ana baixou: +2 B", "c:Ana de novo: +0"])]),
 ("Como utilizar créditos", "Hoje as moedas servem para trocar seu nome.", [
   S("Abra Minha carteira para ver quanto você tem.", "Menu", ["b:Minha carteira"]),
   S("Com 15 ou mais, vá em Configurações e troque o nome.", "Configurações", ["i:Novo nome", "b:Trocar (15 B)"], 1),
   S("Moedas não são dinheiro de verdade e não dá para sacar.", "Carteira", ["c:B não vira dinheiro"])]),
 ("Como compartilhar um projeto", "Mande o endereço do projeto para os amigos.", [
   S("Abra o projeto público.", "Projeto", ["c:Meu jogo"]),
   S("Aperte Copiar link.", "Projeto", ["b:Baixar", "b:Copiar link"], 1),
   S("Cole numa conversa e envie.", "Conversa", ["i:https://…/p/BH-1A2B3C4D", "b:Enviar"], 1)]),
]

def init_app(app):
    app.jinja_env.filters.update(markdown=render_markdown, date=date, datetime=datetime_, size=size)
    app.jinja_env.globals["illustration"] = illustration
