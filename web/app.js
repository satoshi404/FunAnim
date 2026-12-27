/* ===================== FunAnim — aplicação do site =====================
   Tudo aqui é JavaScript puro. Os dados de perfil, favoritos e comentários
   ficam salvos no localStorage do navegador (módulo "Armazenamento" abaixo).
   Quando o servidor do chat existir, basta trocar as funções desse módulo.
*/
(() => {
  "use strict";

  // ===================== Configuração e armazenamento =====================
  const CHAVES = {
    perfil: "funanim.perfil",
    favoritos: "funanim.favoritos",
    comentarios: "funanim.comentarios.", // + id do anime
    progresso: "funanim.progresso",
    vistos: "funanim.vistos",
    audio: "funanim.audio",
  };
  const PERFIL_PADRAO = { nome: "Visitante", avatar: "" };
  const LIMITE_COMENTARIO = 1000;

  function lerConfig(chave, padrao) {
    try {
      const bruto = localStorage.getItem(chave);
      return bruto ? JSON.parse(bruto) : padrao;
    } catch (_) {
      return padrao;
    }
  }

  function gravarConfig(chave, valor) {
    try {
      localStorage.setItem(chave, JSON.stringify(valor));
      return true;
    } catch (_) {
      mostrarToast("Não foi possível salvar neste navegador.", "erro");
      return false;
    }
  }

  function limparPerfil(bruto) {
    const p = bruto && typeof bruto === "object" ? bruto : {};
    const nome = typeof p.nome === "string" && p.nome.trim() ? p.nome.trim().slice(0, 30) : PERFIL_PADRAO.nome;
    const avatar = typeof p.avatar === "string" && p.avatar.startsWith("data:image/") ? p.avatar : "";
    return { nome, avatar };
  }

  function limparFavoritos(bruto) {
    if (!Array.isArray(bruto)) return [];
    return bruto.filter((f) => f && typeof f.id === "string" && typeof f.title === "string");
  }

  function limparProgresso(bruto) {
    if (!Array.isArray(bruto)) return [];
    return bruto.filter((p) => p && typeof p.id === "string" && typeof p.title === "string" && Number.isInteger(p.ep) && p.ep >= 1);
  }

  function limparVistos(bruto) {
    const out = {};
    if (!bruto || typeof bruto !== "object" || Array.isArray(bruto)) return out;
    for (const [k, v] of Object.entries(bruto)) {
      if (Array.isArray(v)) out[k] = [...new Set(v.map(Number).filter((n) => Number.isInteger(n) && n >= 1))];
    }
    return out;
  }

  let perfil = limparPerfil(lerConfig(CHAVES.perfil, PERFIL_PADRAO));
  let favoritos = limparFavoritos(lerConfig(CHAVES.favoritos, []));
  let progresso = limparProgresso(lerConfig(CHAVES.progresso, []));
  let vistos = limparVistos(lerConfig(CHAVES.vistos, {}));
  const audioSalvo = lerConfig(CHAVES.audio, "");
  let audioPreferido = typeof audioSalvo === "string" ? audioSalvo : "";

  // ===================== Textos e traduções =====================
  const GENEROS_PT = {
    Action: "Ação", Adventure: "Aventura", Comedy: "Comédia", Drama: "Drama",
    Fantasy: "Fantasia", Romance: "Romance", "Sci-Fi": "Ficção Científica",
    "Slice of Life": "Slice of Life", Mystery: "Mistério", Supernatural: "Sobrenatural",
    Horror: "Terror", Sports: "Esporte", Music: "Música", Psychological: "Psicológico",
    Thriller: "Suspense", "School": "Escolar", Historical: "Histórico", Mecha: "Mecha",
    "Demons": "Demônios", "Martial Arts": "Artes Marciais", Ecchi: "Ecchi", Military: "Militar",
    Isekai: "Isekai", Josei: "Josei", Seinen: "Seinen", Shounen: "Shounen", Shoujo: "Shoujo",
    Vampire: "Vampiro", "Super Power": "Superpoderes", Game: "Jogos", Harem: "Harem",
    Dementia: "Psicológico", Police: "Policial", Space: "Espaço", Mythology: "Mitologia",
    Magic: "Magia", Samurai: "Samurai", "Sci-Fi": "Ficção Científica", "Gender Bender": "Troca de gênero",
  };

  const STATUS_PT = {
    RELEASING: "Em exibição", "Currently Airing": "Em exibição", Airing: "Em exibição",
    FINISHED: "Finalizado", Finished: "Finalizado", "Finished Airing": "Finalizado",
    NOT_YET_RELEASED: "Em breve", "Not yet aired": "Em breve", "Not Yet Aired": "Em breve",
    HIATUS: "Em hiato", CANCELLED: "Cancelado", Cancelled: "Cancelado",
  };

  const FORMATOS_PT = {
    TV: "TV", MOVIE: "Filme", OVA: "OVA", ONA: "ONA", SPECIAL: "Especial", MUSIC: "Música", TV_SHORT: "TV curta",
  };

  const traducaoGenero = (g) => GENEROS_PT[g] || g;
  const textoStatus = (s) => STATUS_PT[s] || s || "—";
  const textoFormato = (t) => {
    if (!t) return "";
    return FORMATOS_PT[String(t).toUpperCase()] || String(t).toUpperCase();
  };
  const rotuloQualidade = (q) => {
    const v = String(q || "").toLowerCase();
    if (v === "sub") return "legendado";
    if (v === "dub") return "dublado";
    return v || "auto";
  };

  // ===================== Utilidades de DOM =====================
  const $ = (sel, raiz = document) => raiz.querySelector(sel);
  const $$ = (sel, raiz = document) => Array.from(raiz.querySelectorAll(sel));
  const SVG_NS = "http://www.w3.org/2000/svg";

  /** Cria um elemento. Texto entra sempre por textContent (sem innerHTML). */
  function h(tag, props = {}, ...filhos) {
    const el = document.createElement(tag);
    for (const [k, v] of Object.entries(props || {})) {
      if (v === null || v === undefined || v === false) continue;
      if (k === "class") el.className = v;
      else if (k === "dataset") Object.assign(el.dataset, v);
      else if (k === "style" && typeof v === "object") Object.assign(el.style, v);
      else if (k.startsWith("on") && typeof v === "function") el.addEventListener(k.slice(2), v);
      else if (v === true) el.setAttribute(k, "");
      else el.setAttribute(k, String(v));
    }
    for (const c of filhos.flat(Infinity)) {
      if (c === null || c === undefined || c === false) continue;
      el.append(c instanceof Node ? c : document.createTextNode(String(c)));
    }
    return el;
  }

  function iconeCoracao() {
    const s = document.createElementNS(SVG_NS, "svg");
    s.setAttribute("viewBox", "0 0 24 24");
    s.setAttribute("aria-hidden", "true");
    const p = document.createElementNS(SVG_NS, "path");
    p.setAttribute("d", "M12 21s-7.5-4.6-10-9.2C.3 8.4 2.3 4.5 6 4.5c2.2 0 3.8 1.2 6 3.3 2.2-2.1 3.8-3.3 6-3.3 3.7 0 5.7 3.9 4 7.3-2.5 4.6-10 9.2-10 9.2z");
    s.append(p);
    return s;
  }

  /** Só aceita endereços http(s); devolve null para qualquer outra coisa. */
  function urlSegura(valor) {
    if (typeof valor !== "string" || !valor) return null;
    try {
      const u = new URL(valor, location.href);
      return u.protocol === "http:" || u.protocol === "https:" ? u.href : null;
    } catch (_) {
      return null;
    }
  }

  function imagemOuFallback(url, titulo, classeExtra = "") {
    const segura = urlSegura(url);
    const alt = titulo || "Capa do anime";
    if (segura) {
      const img = h("img", { class: classeExtra || null, src: segura, alt, loading: "lazy", referrerpolicy: "no-referrer" });
      img.addEventListener("error", () => {
        img.replaceWith(h("div", { class: ("card-sem-capa " + classeExtra).trim() }, alt));
      });
      return img;
    }
    return h("div", { class: ("card-sem-capa " + classeExtra).trim() }, alt);
  }

  // ===================== Toast =====================
  let toastTimer = null;
  function mostrarToast(mensagem, tipo = "") {
    const t = $("#toast");
    if (!t) return;
    t.textContent = mensagem;
    t.className = "toast" + (tipo === "erro" ? " erro" : "");
    t.hidden = false;
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => { t.hidden = true; }, 2600);
  }

  // ===================== Perfil =====================
  function inicial(nome) {
    const partes = String(nome || "").trim().split(/\s+/).filter(Boolean);
    return (partes.length > 1 ? partes[0][0] + partes[partes.length - 1][0] : (partes[0] || "?").slice(0, 2)).toUpperCase();
  }

  function corAvatar(nome) {
    let hash = 0;
    for (const ch of String(nome || "")) hash = (hash * 31 + ch.codePointAt(0)) % 360;
    return `linear-gradient(135deg, hsl(${hash}, 68%, 48%), hsl(${(hash + 40) % 360}, 68%, 42%))`;
  }

  function avatarEl(nome, avatar, classe = "avatar-md") {
    const el = h("span", { class: "avatar " + classe, "aria-hidden": "true" });
    // O avatar pode ser um dataURL (foto salva pelo redimensionamento) ou um endereço http(s).
    const url = typeof avatar === "string" && avatar.startsWith("data:image/") ? avatar : urlSegura(avatar);
    if (url) {
      const img = h("img", { src: url, alt: "" });
      img.addEventListener("error", () => {
        img.remove();
        el.textContent = inicial(nome);
        el.style.background = corAvatar(nome);
      });
      el.append(img);
    } else {
      el.textContent = inicial(nome);
      el.style.background = corAvatar(nome);
    }
    return el;
  }

  function atualizarPerfilUI() {
    const nome = perfil.nome || PERFIL_PADRAO.nome;
    $("#perfil-nome-topo").textContent = nome;
    const antigo = $("#perfil-avatar-topo");
    const novo = avatarEl(nome, perfil.avatar, "avatar-sm");
    novo.id = "perfil-avatar-topo";
    antigo.replaceWith(novo);
    // Atualiza avatares marcados como "do perfil" (ex.: formulário de comentário).
    $$(".avatar-perfil").forEach((el) => {
      const substituto = avatarEl(nome, perfil.avatar, el.classList.contains("avatar-md") ? "avatar-md avatar-perfil" : "avatar avatar-perfil");
      if (el.id) substituto.id = el.id;
      el.replaceWith(substituto);
    });
  }

  // Redimensiona a foto escolhida para 256x256 (recorte central) e devolve um dataURL.
  function redimensionarImagem(arquivo, tamanho = 256) {
    return new Promise((resolve, reject) => {
      const url = URL.createObjectURL(arquivo);
      const img = new Image();
      img.onload = () => {
        try {
          const canvas = document.createElement("canvas");
          canvas.width = canvas.height = tamanho;
          const ctx = canvas.getContext("2d");
          const lado = Math.min(img.naturalWidth, img.naturalHeight) || tamanho;
          const sx = (img.naturalWidth - lado) / 2;
          const sy = (img.naturalHeight - lado) / 2;
          ctx.drawImage(img, sx, sy, lado, lado, 0, 0, tamanho, tamanho);
          URL.revokeObjectURL(url);
          resolve(canvas.toDataURL("image/jpeg", 0.85));
        } catch (e) {
          URL.revokeObjectURL(url);
          reject(e);
        }
      };
      img.onerror = () => {
        URL.revokeObjectURL(url);
        reject(new Error("imagem inválida"));
      };
      img.src = url;
    });
  }

  let avatarRascunho = perfil.avatar || "";

  function atualizarPreviewPerfil() {
    const preview = $("#perfil-avatar-preview");
    const novo = avatarEl($("#campo-nome").value.trim() || perfil.nome, avatarRascunho, "avatar-xl");
    novo.id = "perfil-avatar-preview";
    preview.replaceWith(novo);
    $("#btn-remover-foto").disabled = !avatarRascunho;
  }

  function abrirPerfil() {
    avatarRascunho = perfil.avatar || "";
    $("#campo-nome").value = perfil.nome === PERFIL_PADRAO.nome ? "" : perfil.nome;
    $("#campo-nome").placeholder = PERFIL_PADRAO.nome;
    $("#campo-foto").value = "";
    atualizarPreviewPerfil();
    $("#dlg-perfil").showModal();
  }

  // ===================== Favoritos =====================
  const indiceFavorito = (id) => favoritos.findIndex((f) => f.id === id);
  const ehFavorito = (id) => indiceFavorito(id) >= 0;

  function capturaFavorito(anime) {
    return {
      id: anime.id,
      title: anime.title,
      title_english: anime.title_english || null,
      image_url: anime.image_url || null,
      year: anime.year || null,
      type: anime.type || null,
      episodes: anime.episodes || null,
      rating: anime.rating === null || anime.rating === undefined ? null : anime.rating,
      status: anime.status || null,
      adicionado_em: new Date().toISOString(),
    };
  }

  function alternarFavorito(anime) {
    const i = indiceFavorito(anime.id);
    let agora;
    if (i >= 0) {
      favoritos.splice(i, 1);
      agora = false;
    } else {
      favoritos.unshift(capturaFavorito(anime));
      agora = true;
    }
    if (!gravarConfig(CHAVES.favoritos, favoritos)) return !agora;
    atualizarContadorFavoritos();
    return agora;
  }

  function atualizarContadorFavoritos() {
    const el = $("#fav-contador");
    if (!el) return;
    el.hidden = favoritos.length === 0;
    el.textContent = favoritos.length > 99 ? "99+" : String(favoritos.length);
  }

  function estadoBotaoFav(btn, ativo) {
    btn.classList.toggle("btn-favoritar-ativo", ativo);
    btn.setAttribute("aria-pressed", String(ativo));
    const span = btn.querySelector("span");
    if (span) span.textContent = ativo ? "Favoritado" : "Favoritar";
  }

  // ===================== Continuar assistindo e áudio preferido =====================
  const MAX_PROGRESSO = 30;
  const LIMIAR_FIM = 0.92; // 92% do vídeo conta como episódio visto

  function formatarTempo(segundos) {
    const s = Math.max(0, Math.floor(Number(segundos) || 0));
    const h = Math.floor(s / 3600);
    const m = Math.floor((s % 3600) / 60);
    const r = s % 60;
    if (h > 0) return h + "h " + String(m).padStart(2, "0") + "min";
    return m + ":" + String(r).padStart(2, "0");
  }

  const acharProgresso = (id) => progresso.find((p) => p.id === id) || null;

  function salvarProgresso(anime, ep, tempo, duracao) {
    if (!anime || !anime.id || !Number.isInteger(ep) || ep < 1) return false;
    const registro = {
      id: anime.id,
      title: anime.title || "Sem título",
      image_url: anime.image_url || null,
      ep,
      tempo: Math.max(0, Number(tempo) || 0),
      duracao: Math.max(0, Number(duracao) || 0),
      atualizado_em: new Date().toISOString(),
    };
    const i = progresso.findIndex((p) => p.id === anime.id);
    if (i >= 0) progresso[i] = registro;
    else progresso.unshift(registro);
    progresso.sort((a, b) => String(b.atualizado_em).localeCompare(String(a.atualizado_em)));
    if (progresso.length > MAX_PROGRESSO) progresso.length = MAX_PROGRESSO;
    return gravarConfig(CHAVES.progresso, progresso);
  }

  function removerProgresso(id) {
    const antes = progresso.length;
    progresso = progresso.filter((p) => p.id !== id);
    if (progresso.length !== antes) gravarConfig(CHAVES.progresso, progresso);
    if (rotaAtual.secao === "" || rotaAtual.secao === "home") renderContinuar();
  }

  function marcarVisto(animeId, ep) {
    if (!animeId || !Number.isInteger(ep) || ep < 1) return;
    const atual = new Set(vistos[animeId] || []);
    if (atual.has(ep)) return;
    atual.add(ep);
    vistos[animeId] = [...atual].sort((a, b) => a - b);
    gravarConfig(CHAVES.vistos, vistos);
  }

  const ehVisto = (animeId, ep) => Array.isArray(vistos[animeId]) && vistos[animeId].includes(ep);

  function indiceAudioPreferido(lista) {
    if (!audioPreferido) return 0;
    const i = lista.findIndex((s) => tipoAudioStream(s) === audioPreferido);
    return i >= 0 ? i : 0;
  }

  function renderContinuar() {
    const el = $("#continuar-linha");
    if (!el) return;
    const itens = progresso.filter((p) => p && p.id && p.title);
    if (!itens.length) {
      el.hidden = true;
      el.replaceChildren();
      return;
    }
    el.hidden = false;
    const cards = itens.map((p) => {
      const total = Number(p.duracao) || 0;
      const tempo = Math.max(0, Number(p.tempo) || 0);
      const pct = total > 0 ? Math.min(100, Math.round((tempo / total) * 100)) : 0;
      const detalhe = tempo > 0
        ? "Aos " + formatarTempo(tempo) + (pct ? " · " + pct + "%" : "")
        : "Episódio " + p.ep + " · começar";
      const btnRemover = h("button", { class: "card-remover", type: "button", "aria-label": "Remover " + p.title + " de continuar assistindo", title: "Remover" }, "✕");
      btnRemover.addEventListener("click", (ev) => {
        ev.stopPropagation();
        removerProgresso(p.id);
        mostrarToast("Removido de continuar assistindo");
      });
      const card = h("article", { class: "card card-continuar", tabindex: "0", role: "link", "aria-label": "Continuar " + p.title + ", episódio " + p.ep },
        h("div", { class: "card-poster" },
          imagemOuFallback(p.image_url, p.title),
          h("span", { class: "card-ep" }, "Ep " + p.ep),
          btnRemover,
          h("div", { class: "card-progresso", "aria-hidden": "true" }, h("span", { style: { width: pct + "%" } }))
        ),
        h("h3", { class: "card-titulo", title: p.title }, p.title),
        h("p", { class: "card-meta" }, detalhe)
      );
      const abrir = () => { location.hash = "#/anime/" + encodeURIComponent(p.id) + "/ep/" + p.ep; };
      card.addEventListener("click", (ev) => { if (!ev.target.closest(".card-remover")) abrir(); });
      card.addEventListener("keydown", (ev) => {
        if (ev.key === "Enter" || ev.key === " ") { ev.preventDefault(); abrir(); }
      });
      return card;
    });
    el.replaceChildren(
      h("section", { class: "linha", "aria-label": "Continuar assistindo" },
        h("div", { class: "linha-topo" },
          h("h2", { class: "linha-titulo" }, "Continuar assistindo"),
          h("span", { class: "linha-qtde" }, cards.length === 1 ? "1 anime" : cards.length + " animes")
        ),
        h("div", { class: "carrossel" }, cards)
      )
    );
  }

  // ===================== Cards =====================
  function metaCurta(anime) {
    const partes = [];
    if (anime.year) partes.push(anime.year);
    const formato = textoFormato(anime.type);
    if (formato) partes.push(formato);
    if (anime.episodes) partes.push(anime.episodes + (Number(anime.episodes) === 1 ? " ep" : " eps"));
    return partes.join(" • ") || "—";
  }

  function botaoFavoritoCard(anime) {
    const ativo = ehFavorito(anime.id);
    const btn = h("button", {
      class: "card-fav" + (ativo ? " ativo" : ""),
      type: "button",
      "aria-pressed": String(ativo),
      "aria-label": ativo ? "Remover " + anime.title + " dos favoritos" : "Adicionar " + anime.title + " aos favoritos",
    }, iconeCoracao());
    btn.addEventListener("click", (ev) => {
      ev.stopPropagation();
      const agora = alternarFavorito(anime);
      btn.classList.toggle("ativo", agora);
      btn.setAttribute("aria-pressed", String(agora));
      btn.setAttribute("aria-label", (agora ? "Remover " : "Adicionar ") + anime.title + (agora ? " dos favoritos" : " aos favoritos"));
      mostrarToast(agora ? "Adicionado aos favoritos" : "Removido dos favoritos");
      if (rotaAtual.secao === "favoritos") renderFavoritos();
    });
    return btn;
  }

  function fonteAnime(anime) {
    const meta = anime && anime.source_metadata;
    if (!meta || typeof meta !== "object") return "";
    // Mostra só o áudio (Dublado/Legendado). O nome da API fica interno.
    return typeof meta.audio === "string" ? meta.audio : "";
  }

  function cardAnime(anime) {
    const titulo = anime.title || "Sem título";
    const score = Number(anime.rating);
    const fonte = fonteAnime(anime);
    const card = h("article", { class: "card", tabindex: "0", role: "link", "aria-label": "Ver detalhes de " + titulo },
      h("div", { class: "card-poster" },
        imagemOuFallback(anime.image_url, titulo),
        Number.isFinite(score) && score > 0 ? h("span", { class: "card-score", "aria-label": "Nota " + score.toFixed(1) }, score.toFixed(1)) : null,
        botaoFavoritoCard(anime)
      ),
      h("h3", { class: "card-titulo", title: titulo }, titulo),
      h("p", { class: "card-meta" }, metaCurta(anime)),
      fonte ? h("p", { class: "card-fonte", title: fonte }, fonte) : null
    );
    const abrir = () => { location.hash = "#/anime/" + encodeURIComponent(anime.id); };
    card.addEventListener("click", (ev) => { if (!ev.target.closest(".card-fav")) abrir(); });
    card.addEventListener("keydown", (ev) => {
      if (ev.key === "Enter" || ev.key === " ") { ev.preventDefault(); abrir(); }
    });
    return card;
  }

  // ===================== Página inicial (lançamentos) =====================
  let discover = null;
  let discoverErro = null;
  let carregandoDiscover = false;
  let generoAtivo = "todos";

  async function carregarDiscover(forcar = false) {
    if (discover && !forcar) { renderHome(); return; }
    carregandoDiscover = true;
    discoverErro = null;
    renderHome();
    try {
      const resp = await fetch("/discover", { headers: { Accept: "application/json" } });
      if (!resp.ok) throw new Error("HTTP " + resp.status);
      discover = await resp.json();
    } catch (_) {
      discoverErro = "Não foi possível carregar os lançamentos. Verifique se a API está rodando.";
    } finally {
      carregandoDiscover = false;
      renderHome();
    }
  }

  function renderHero() {
    const hero = $("#hero");
    hero.replaceChildren();
    const destaque = discover && discover.featured;
    if (!destaque) { hero.hidden = true; return; }
    hero.hidden = false;

    const titulo = destaque.title_english && destaque.title_english !== destaque.title ? destaque.title : (destaque.title || "Destaque");
    const selo = `Lançamentos · ${discover.season_label || discover.season || ""} de ${discover.season_year || ""}`;
    const capaUrl = urlSegura(destaque.image_url);
    const fundo = h("div", { class: "hero-fundo" });
    if (capaUrl) fundo.style.backgroundImage = "url(" + JSON.stringify(capaUrl) + ")";

    const meta = [];
    if (destaque.year) meta.push(destaque.year);
    if (textoFormato(destaque.type)) meta.push(textoFormato(destaque.type));
    if (destaque.episodes) meta.push(destaque.episodes + " episódios");
    if (destaque.rating) meta.push("★ " + Number(destaque.rating).toFixed(1));
    if (destaque.studios && destaque.studios.length) meta.push(destaque.studios[0]);

    const btnFav = h("button", { class: "btn btn-ghost", type: "button" },
      iconeCoracao(), h("span", {}, ehFavorito(destaque.id) ? "Favoritado" : "Favoritar"));
    estadoBotaoFav(btnFav, ehFavorito(destaque.id));
    btnFav.addEventListener("click", () => {
      const agora = alternarFavorito(destaque);
      estadoBotaoFav(btnFav, agora);
      mostrarToast(agora ? "Adicionado aos favoritos" : "Removido dos favoritos");
    });

    hero.append(
      fundo,
      h("div", { class: "hero-camada" }),
      h("div", { class: "hero-conteudo" },
        imagemOuFallback(destaque.image_url, titulo, "hero-poster"),
        h("div", { class: "hero-texto" },
          h("span", { class: "hero-selo" }, "Destaque · " + selo),
          h("h1", { class: "hero-titulo" }, titulo),
          h("div", { class: "hero-meta" }, meta.map((m) => h("span", {}, m))),
          destaque.synopsis ? h("p", { class: "hero-sinopse" }, destaque.synopsis) : null,
          destaque.genres && destaque.genres.length
            ? h("ul", { class: "anime-generos" }, destaque.genres.slice(0, 5).map((g) => h("li", {}, traducaoGenero(g))))
            : null,
          h("div", { class: "hero-acoes" },
            h("a", { class: "btn btn-primario", href: "#/anime/" + encodeURIComponent(destaque.id) }, "Ver detalhes"),
            btnFav
          )
        )
      )
    );
  }

  function renderHome() {
    renderContinuar();
    const carregandoEl = $("#home-carregando");
    const erroEl = $("#home-erro");
    const chipsEl = $("#generos-chips");
    const linhasEl = $("#discover-linhas");
    const heroEl = $("#hero");

    if (discoverErro && !discover) {
      heroEl.hidden = true;
      chipsEl.replaceChildren();
      linhasEl.replaceChildren();
      carregandoEl.hidden = true;
      erroEl.hidden = false;
      erroEl.className = "estado estado-erro";
      erroEl.replaceChildren(
        h("p", {}, discoverErro),
        h("button", { class: "btn btn-primario", type: "button", onclick: () => carregarDiscover(true) }, "Tentar novamente")
      );
      return;
    }

    erroEl.hidden = true;

    if (!discover) {
      heroEl.hidden = true;
      chipsEl.replaceChildren();
      linhasEl.replaceChildren();
      carregandoEl.hidden = false;
      carregandoEl.textContent = "Carregando lançamentos recentes...";
      return;
    }

    carregandoEl.hidden = true;
    const secoes = Array.isArray(discover.genres) ? discover.genres : [];
    if (generoAtivo !== "todos" && !secoes.some((s) => s.key === generoAtivo)) generoAtivo = "todos";

    renderHero();

    const chips = [h("button", { class: "chip" + (generoAtivo === "todos" ? " ativo" : ""), type: "button", role: "tab", "aria-selected": String(generoAtivo === "todos"), onclick: () => { generoAtivo = "todos"; renderHome(); } }, "Todos")];
    for (const secao of secoes) {
      chips.push(h("button", {
        class: "chip" + (generoAtivo === secao.key ? " ativo" : ""),
        type: "button", role: "tab", "aria-selected": String(generoAtivo === secao.key),
        onclick: () => { generoAtivo = secao.key; renderHome(); },
      }, secao.name));
    }
    chipsEl.replaceChildren(...chips);

    const visiveis = secoes.filter((s) => generoAtivo === "todos" || s.key === generoAtivo);
    if (!visiveis.length) {
      linhasEl.replaceChildren(h("div", { class: "estado" }, "Nenhum lançamento encontrado para esta temporada."));
      return;
    }
    linhasEl.replaceChildren(...visiveis.map((secao) => {
      const animes = (secao.animes || []).filter((a) => a && a.id);
      return h("section", { class: "linha", "aria-label": secao.name },
        h("div", { class: "linha-topo" },
          h("h2", { class: "linha-titulo" }, secao.name),
          h("span", { class: "linha-qtde" }, animes.length + (animes.length === 1 ? " anime" : " animes"))
        ),
        h("div", { class: "carrossel" }, animes.map((a) => cardAnime(a)))
      );
    }));
  }

  // ===================== Busca =====================
  let buscaSeq = 0;

  async function carregarBusca(q) {
    const seq = ++buscaSeq;
    $("#busca-titulo").textContent = "Resultados para “" + q + "”";
    $("#busca-info").textContent = "";
    const grade = $("#busca-grade");
    grade.replaceChildren();
    const vazio = $("#busca-vazio");
    vazio.hidden = true;
    const carregando = $("#busca-carregando");
    carregando.hidden = false;
    carregando.textContent = "Buscando animes...";

    try {
      const resp = await fetch("/search?q=" + encodeURIComponent(q) + "&limit=50", { headers: { Accept: "application/json" } });
      if (seq !== buscaSeq) return;
      if (!resp.ok) throw new Error("HTTP " + resp.status);
      const data = await resp.json();
      if (seq !== buscaSeq) return;
      const animes = Array.isArray(data.animes) ? data.animes : [];
      carregando.hidden = true;
      $("#busca-info").textContent = animes.length
        ? (animes.length === 1 ? "1 anime encontrado" : animes.length + " animes encontrados")
        : "";
      if (!animes.length) {
        const fontesComErro = Object.entries(data.sources || {})
          .filter(([, v]) => v && Array.isArray(v.errors) && v.errors.length)
          .map(([k]) => k);
        vazio.hidden = false;
        vazio.className = "estado";
        vazio.replaceChildren(
          h("div", { class: "estado-icone" }, "🔍"),
          h("p", {}, "Nenhum anime encontrado para “" + q + "”."),
          fontesComErro.length
            ? h("p", {}, "Algumas fontes não responderam. Tente novamente mais tarde.")
            : h("p", {}, "Tente outro nome ou um título alternativo.")
        );
        return;
      }
      grade.replaceChildren(...animes.map((a) => cardAnime(a)));
    } catch (_) {
      if (seq !== buscaSeq) return;
      carregando.hidden = true;
      vazio.hidden = false;
      vazio.className = "estado estado-erro";
      vazio.replaceChildren(
        h("p", {}, "Não foi possível fazer a busca. Verifique se a API está rodando."),
        h("button", { class: "btn btn-primario", type: "button", onclick: () => carregarBusca(q) }, "Tentar novamente")
      );
    }
  }

  // ===================== Catálogo AnimeFire (lista paginada) =====================
  let catalogoSeq = 0;

  function renderPaginacao(pagina, ultima) {
    const nav = $("#catalogo-paginacao");
    if (!nav) return;
    if (!Number.isFinite(ultima) || ultima <= 1) {
      nav.hidden = true;
      nav.replaceChildren();
      return;
    }
    nav.hidden = false;

    const item = (destino, texto, atual) => {
      if (atual) return h("span", { class: "btn btn-pequeno btn-primario", "aria-current": "page" }, texto);
      if (!destino) return h("span", { class: "btn btn-pequeno btn-ghost", "aria-disabled": "true" }, texto);
      return h("a", { class: "btn btn-pequeno btn-ghost", href: destino, rel: texto === "Primeira" || texto === "Última" ? "" : null }, texto);
    };

    const paginas = [item(pagina > 1 ? (pagina - 1 === 1 ? "#/catalogo" : "#/catalogo/" + (pagina - 1)) : null, "← Anterior", false)];
    const inicio = Math.max(1, pagina - 2);
    const fim = Math.min(ultima, pagina + 2);
    if (inicio > 1) paginas.push(item("#/catalogo", "1", false), inicio > 2 ? h("span", { class: "paginacao-pontos" }, "…") : null);
    for (let n = inicio; n <= fim; n++) {
      paginas.push(item("#/catalogo/" + n, String(n), n === pagina));
    }
    if (fim < ultima) paginas.push(fim < ultima - 1 ? h("span", { class: "paginacao-pontos" }, "…") : null, item("#/catalogo/" + ultima, String(ultima), false));
    paginas.push(item(pagina < ultima ? "#/catalogo/" + (pagina + 1) : null, "Próxima →", false));

    nav.replaceChildren(
      ...paginas,
      h("span", { class: "paginacao-atual" }, "Página " + pagina + " de " + ultima)
    );
  }

  async function carregarCatalogo(pagina) {
    const seq = ++catalogoSeq;
    const grade = $("#catalogo-grade");
    const info = $("#catalogo-info");
    const carregando = $("#catalogo-carregando");
    const vazio = $("#catalogo-vazio");
    const pag = $("#catalogo-paginacao");
    vazio.hidden = true;
    pag.hidden = true;
    pag.replaceChildren();
    info.textContent = "";
    grade.replaceChildren();
    carregando.hidden = false;
    carregando.className = "estado";
    carregando.textContent = "Carregando catálogo...";

    try {
      const resp = await fetch("/animefire/catalogo?page=" + encodeURIComponent(pagina), { headers: { Accept: "application/json" } });
      if (seq !== catalogoSeq) return;
      if (!resp.ok) throw new Error("HTTP " + resp.status);
      const data = await resp.json();
      if (seq !== catalogoSeq) return;
      const animes = (Array.isArray(data.animes) ? data.animes : []).filter((a) => a && a.id);
      const paginaAtual = Number(data.page) > 0 ? Number(data.page) : pagina;
      const ultima = Number(data.last_page) || paginaAtual;
      const total = Number(data.total);
      carregando.hidden = true;
      if (!animes.length) {
        vazio.hidden = false;
        vazio.className = "estado";
        vazio.replaceChildren(
          h("p", {}, "Nenhum anime encontrado nesta página."),
          h("a", { class: "btn btn-primario", href: "#/catalogo" }, "Voltar à primeira página")
        );
        return;
      }
      info.textContent = "Página " + paginaAtual + " de " + ultima
        + (Number.isFinite(total) && total > 0 ? " · " + total + " animes no total" : "")
        + " · Dublados e legendados";
      grade.replaceChildren(...animes.map((a) => cardAnime(a)));
      renderPaginacao(paginaAtual, ultima);
    } catch (_) {
      if (seq !== catalogoSeq) return;
      carregando.hidden = false;
      carregando.className = "estado estado-erro";
      carregando.replaceChildren(
        h("p", {}, "Não foi possível carregar o catálogo."),
        h("button", { class: "btn btn-primario", type: "button", onclick: () => carregarCatalogo(pagina) }, "Tentar novamente")
      );
    }
  }

  // ===================== Favoritos (página) =====================
  function renderFavoritos() {
    const grade = $("#favoritos-grade");
    const vazio = $("#favoritos-vazio");
    grade.replaceChildren(...favoritos.map((f) => cardAnime(f)));
    $("#favoritos-info").textContent = favoritos.length
      ? (favoritos.length === 1 ? "1 anime salvo" : favoritos.length + " animes salvos")
      : "";
    vazio.hidden = favoritos.length > 0;
    grade.hidden = favoritos.length === 0;
  }

  // ===================== Detalhes do anime =====================
  let animeSeq = 0;
  let animeAtual = null;
  let epAtual = null;
  let streamsAtuais = [];
  let streamsRotulos = [];
  let streamIdx = -1;

  function rotuloAtual(i) {
    return streamsRotulos[i] || "atual";
  }
  let hls = null;
  let timerProximo = null;
  let proxElAtual = null;
  let salvarProgressoAgora = null;
  let acaoPendenteAnime = null;

  function limparTimerProximo() {
    if (timerProximo) { clearInterval(timerProximo); timerProximo = null; }
    if (proxElAtual) { proxElAtual.hidden = true; proxElAtual.replaceChildren(); }
  }

  function rotuloNivelHls(nivel, indice) {
    const alt = Number(nivel && nivel.height) || 0;
    if (alt > 0) return alt + "p";
    const bits = Number(nivel && nivel.bitrate) || 0;
    return bits > 0 ? Math.round(bits / 1000) + " kbps" : "Nível " + (indice + 1);
  }

  function destruirPlayer() {
    limparTimerProximo();
    if (hls) {
      try { hls.destroy(); } catch (_) { /* ignora */ }
      hls = null;
    }
    const video = $("#player");
    if (video) {
      try {
        video.pause();
        video.removeAttribute("src");
        video.load();
      } catch (_) { /* ignora */ }
    }
  }

  function tipoAudioStream(s) {
    const texto = [s.audio, ...(Array.isArray(s.quality) ? s.quality : []), s.site_name]
      .filter(Boolean).join(" ").toLowerCase();
    if (/dublado|\bdub\b/.test(texto)) return "Dublado";
    return "Legendado";
  }

  function ordenarStreams(lista) {
    const validos = (Array.isArray(lista) ? lista : []).filter((s) => s && typeof s.url === "string" && s.url);
    const comProxy = validos.filter((s) => /proxy/i.test(String(s.site_name || "")));
    const diretos = validos.filter((s) => !/proxy/i.test(String(s.site_name || "")));
    const ordenados = [...comProxy, ...diretos];
    // Dublado primeiro; a ordenação mantém a ordem relativa dentro de cada áudio.
    return ordenados.sort((a, b) => (tipoAudioStream(a) === "Dublado" ? 0 : 1) - (tipoAudioStream(b) === "Dublado" ? 0 : 1));
  }

  // Rótulos do seletor: "Dublado", "Legendado 1", "Legendado 2"...
  function rotulosAudio(lista) {
    const audios = lista.map(tipoAudioStream);
    const total = {};
    for (const a of audios) total[a] = (total[a] || 0) + 1;
    const vistos = {};
    return audios.map((a) => {
      if (total[a] <= 1) return a;
      vistos[a] = (vistos[a] || 0) + 1;
      return a + " " + vistos[a];
    });
  }

  async function abrirAnime(id, opcoes = {}) {
    const seq = ++animeSeq;
    if (salvarProgressoAgora) { salvarProgressoAgora(); salvarProgressoAgora = null; }
    mostrarView("anime");
    destruirPlayer();
    acaoPendenteAnime = null;
    if (opcoes && Number.isInteger(opcoes.ep) && opcoes.ep >= 1) {
      acaoPendenteAnime = { id: id, ep: opcoes.ep, inicio: Number(opcoes.inicio) || 0 };
    }
    animeAtual = null;
    epAtual = null;
    streamsAtuais = [];
    streamIdx = -1;
    const conteudo = $("#anime-conteudo");
    conteudo.replaceChildren();
    const carregando = $("#anime-carregando");
    carregando.hidden = false;
    carregando.textContent = "Carregando detalhes...";
    try {
      const resp = await fetch("/anime/" + encodeURIComponent(id), { headers: { Accept: "application/json" } });
      if (seq !== animeSeq) return;
      if (resp.status === 404) throw new Error("nao_encontrado");
      if (!resp.ok) throw new Error("HTTP " + resp.status);
      const data = await resp.json();
      if (seq !== animeSeq) return;
      if (!data || !data.anime) throw new Error("sem_dados");
      animeAtual = data.anime;
      renderAnime();
    } catch (e) {
      if (seq !== animeSeq) return;
      carregando.hidden = true;
      conteudo.replaceChildren(h("div", { class: "estado estado-erro" },
        h("p", {}, e.message === "nao_encontrado"
          ? "Anime não encontrado."
          : "Não foi possível carregar os detalhes. Verifique se a API está rodando."),
        h("a", { class: "btn btn-primario", href: "#/" }, "Voltar ao início")
      ));
    }
  }

  function renderAnime() {
    const a = animeAtual;
    const conteudo = $("#anime-conteudo");
    $("#anime-carregando").hidden = true;
    conteudo.replaceChildren();

    const principal = a.title || "Sem título";
    const secundarios = [...new Set([a.title_english, a.title_japanese].filter((t) => t && t !== principal))];

    // ---- Cabeçalho do anime ----
    const capa = h("div", { class: "anime-capa" });
    const capaUrl = urlSegura(a.image_url);
    if (capaUrl) capa.style.backgroundImage = "url(" + JSON.stringify(capaUrl) + ")";

    const metaItens = [];
    if (a.year) metaItens.push(a.year);
    if (textoFormato(a.type)) metaItens.push(textoFormato(a.type));
    if (a.episodes) metaItens.push(a.episodes + (Number(a.episodes) === 1 ? " episódio" : " episódios"));
    if (textoStatus(a.status) !== "—") metaItens.push(textoStatus(a.status));
    if (Number.isFinite(Number(a.rating)) && Number(a.rating) > 0) metaItens.push("★ " + Number(a.rating).toFixed(1));
    if (Array.isArray(a.studios) && a.studios.length) metaItens.push(a.studios.slice(0, 2).join(", "));

    const btnFav = h("button", { class: "btn btn-ghost", type: "button" }, iconeCoracao(), h("span", {}, "Favoritar"));
    estadoBotaoFav(btnFav, ehFavorito(a.id));
    btnFav.addEventListener("click", () => {
      const agora = alternarFavorito(a);
      estadoBotaoFav(btnFav, agora);
      mostrarToast(agora ? "Adicionado aos favoritos" : "Removido dos favoritos");
    });

    const progInicial = acharProgresso(a.id);
    const epInicial = progInicial && Number.isInteger(progInicial.ep) && progInicial.ep >= 1 ? progInicial.ep : 1;
    const tempoInicial = progInicial && progInicial.ep === epInicial && Number(progInicial.tempo) > 0 ? Number(progInicial.tempo) : 0;
    const rotuloAssistir = tempoInicial > 0
      ? "▶ Continuar Ep " + epInicial + " (" + formatarTempo(tempoInicial) + ")"
      : (progInicial && epInicial > 1 ? "▶ Assistir Ep " + epInicial : "▶ Assistir agora");
    const btnAssistir = h("button", { class: "btn btn-primario", type: "button" }, rotuloAssistir);

    const cabecalho = h("div", { class: "anime" },
      capa,
      h("div", { class: "anime-camada" }),
      h("div", { class: "anime-conteudo" },
        imagemOuFallback(a.image_url, principal, "anime-poster"),
        h("div", { class: "anime-info" },
          h("h1", { class: "anime-titulo" }, principal),
          secundarios.length ? h("p", { class: "anime-subtitulo" }, secundarios.join(" · ")) : null,
          metaItens.length ? h("ul", { class: "anime-meta" }, metaItens.map((m) => h("li", {}, m))) : null,
          Array.isArray(a.genres) && a.genres.length
            ? h("ul", { class: "anime-generos" }, a.genres.map((g) => h("li", {}, traducaoGenero(g))))
            : null,
          h("p", { class: "anime-sinopse" }, a.synopsis || "Sem sinopse disponível."),
          h("div", { class: "anime-acoes" }, btnAssistir, btnFav, h("a", { class: "btn btn-ghost", href: "#/" }, "Voltar ao início"))
        )
      )
    );

    // ---- Player ----
    const video = h("video", { id: "player", controls: true, playsinline: true, preload: "metadata" });
    const avisoEl = h("div", { class: "player-aviso" });
    const selectFonte = h("select", { "aria-label": "Escolher áudio do vídeo", hidden: true });
    const selectQualidade = h("select", { "aria-label": "Escolher qualidade do vídeo", hidden: true });
    const proxEl = h("div", { class: "player-proxima", hidden: true });
    proxElAtual = proxEl;
    const playerTitulo = h("h2", { class: "player-titulo" }, "Player");
    const rotuloQualidade = h("label", { class: "player-fonte", hidden: true }, "Qualidade:", selectQualidade);

    let nivelAtual = -1;
    let tentativasRede = 0;
    let inicioPendente = 0;

    selectFonte.addEventListener("change", () => {
      const i = Number(selectFonte.value);
      if (!Number.isInteger(i) || i < 0 || !streamsAtuais[i]) return;
      const audio = tipoAudioStream(streamsAtuais[i]);
      if (audio !== audioPreferido) {
        audioPreferido = audio;
        gravarConfig(CHAVES.audio, audioPreferido);
      }
      inicioPendente = video.currentTime > 1 ? video.currentTime : 0;
      tocarStream(i, false);
    });
    selectQualidade.addEventListener("change", () => {
      nivelAtual = Number(selectQualidade.value);
      if (!Number.isFinite(nivelAtual)) nivelAtual = -1;
      if (hls && typeof hls.currentLevel === "number") {
        hls.currentLevel = nivelAtual;
        const nome = selectQualidade.options[selectQualidade.selectedIndex] ? selectQualidade.options[selectQualidade.selectedIndex].textContent : "Automático";
        mostrarToast("Qualidade: " + nome);
      }
    });
    const areaPlayer = h("section", { class: "player-area", "aria-label": "Player de vídeo" },
      h("div", { class: "player-topo" },
        playerTitulo,
        h("div", { class: "player-controles" },
          h("label", { class: "player-fonte" }, "Áudio:", selectFonte),
          rotuloQualidade
        )
      ),
      h("div", { class: "player-video" }, video, avisoEl, proxEl)
    );

    function mostrarAviso(titulo, texto = "") {
      avisoEl.replaceChildren(h("div", {}, h("strong", {}, titulo), texto ? h("span", {}, texto) : null));
      avisoEl.hidden = false;
    }

    function limparQualidade() {
      selectQualidade.hidden = true;
      selectQualidade.replaceChildren();
      rotuloQualidade.hidden = true;
      nivelAtual = -1;
    }

    function montarQualidades(levels) {
      const lista = Array.isArray(levels) ? levels : [];
      const opcoes = [h("option", { value: "-1" }, "Automático")];
      const alturasVistas = new Set();
      lista.forEach((lv, idx) => {
        const alt = Number(lv && lv.height) || 0;
        if (alt > 0 && alturasVistas.has(alt)) return;
        if (alt > 0) alturasVistas.add(alt);
        opcoes.push(h("option", { value: String(idx) }, rotuloNivelHls(lv, idx)));
      });
      selectQualidade.replaceChildren(...opcoes);
      selectQualidade.value = String(nivelAtual);
      const mostrar = opcoes.length > 1;
      selectQualidade.hidden = !mostrar;
      rotuloQualidade.hidden = !mostrar;
    }

    function aplicarInicioPendente() {
      if (!(inicioPendente > 0)) return;
      const alvo = inicioPendente;
      inicioPendente = 0;
      try {
        if (Number.isFinite(video.duration) && alvo >= video.duration - 3) return;
        video.currentTime = alvo;
        if (alvo > 10) mostrarToast("Continuando de " + formatarTempo(alvo));
      } catch (_) { /* ignora */ }
    }

    function tentarProxima(motivo) {
      if (!streamsAtuais.length) { mostrarAviso("Nenhuma fonte disponível"); return; }
      if (streamIdx + 1 < streamsAtuais.length) {
        mostrarToast((motivo || "Essa fonte falhou.") + " Tentando outra fonte...", "erro");
        if (video.currentTime > 1) inicioPendente = video.currentTime;
        tocarStream(streamIdx + 1, true);
      } else {
        destruirPlayer();
        mostrarAviso("Não foi possível carregar o vídeo", "As fontes disponíveis para este episódio não responderam. Tente outro episódio ou mais tarde.");
      }
    }

    function mostrarProxima(prox) {
      limparTimerProximo();
      let restante = 5;
      const texto = h("strong", {}, "Próximo episódio em " + restante + "s");
      const btnAgora = h("button", { class: "btn btn-primario btn-pequeno", type: "button" }, "Assistir agora");
      const btnCancelar = h("button", { class: "btn btn-ghost btn-pequeno", type: "button" }, "Cancelar");
      btnAgora.addEventListener("click", () => { limparTimerProximo(); escolherEpisodio(prox, { auto: true }); });
      btnCancelar.addEventListener("click", limparTimerProximo);
      proxEl.replaceChildren(
        texto,
        h("span", {}, "Episódio " + prox + " começa automaticamente."),
        h("div", { class: "player-proxima-acoes" }, btnAgora, btnCancelar)
      );
      proxEl.hidden = false;
      timerProximo = setInterval(() => {
        restante -= 1;
        if (restante <= 0) {
          limparTimerProximo();
          escolherEpisodio(prox, { auto: true });
          return;
        }
        texto.textContent = "Próximo episódio em " + restante + "s";
      }, 1000);
    }

    function tocarStream(indice, automatico) {
      if (!streamsAtuais.length) { mostrarAviso("Nenhuma fonte disponível"); return; }
      if (indice < 0 || indice >= streamsAtuais.length) indice = 0;
      streamIdx = indice;
      selectFonte.value = String(indice);
      tentativasRede = 0;
      limparTimerProximo();
      destruirPlayer();
      limparQualidade();
      const stream = streamsAtuais[indice];
      const url = urlSegura(stream.url);
      if (!url) { tentarProxima("Endereço de vídeo inválido."); return; }
      avisoEl.hidden = true;
      const Hls = window.Hls;
      const ehHls = stream.is_m3u8 === true || (stream.is_m3u8 !== false && /\.m3u8/i.test(url));
      video.addEventListener("loadedmetadata", aplicarInicioPendente, { once: true });
      if (!ehHls) {
        video.src = url;
        video.addEventListener("error", () => tentarProxima("O áudio “" + rotuloAtual(indice) + "” falhou."), { once: true });
        const p = video.play();
        if (p && typeof p.catch === "function") p.catch(() => { /* autoplay bloqueado */ });
      } else if (Hls && typeof Hls.isSupported === "function" && Hls.isSupported()) {
        const player = new Hls({
          maxBufferLength: 60,
          maxMaxBufferLength: 180,
          backBufferLength: 90,
          enableWorker: true,
        });
        hls = player;
        player.on(Hls.Events.MANIFEST_PARSED, () => {
          if (hls !== player) return;
          montarQualidades(player.levels);
          const p = video.play();
          if (p && typeof p.catch === "function") p.catch(() => { /* autoplay bloqueado */ });
        });
        player.on(Hls.Events.FRAG_LOADED, () => {
          if (hls !== player) return;
          tentativasRede = 0;
          if (!avisoEl.hidden) avisoEl.hidden = true;
        });
        player.on(Hls.Events.ERROR, (_ev, data) => {
          if (!data || !data.fatal || hls !== player) return;
          if (data.type === Hls.ErrorTypes.NETWORK_ERROR && tentativasRede < 3) {
            tentativasRede += 1;
            mostrarAviso("Reconectando...", "A rede oscilou. Tentando continuar de onde parou.");
            setTimeout(() => {
              if (hls === player) player.startLoad();
            }, 1200 * tentativasRede);
            return;
          }
          if (data.type === Hls.ErrorTypes.MEDIA_ERROR && tentativasRede < 2) {
            tentativasRede += 1;
            player.recoverMediaError();
            return;
          }
          tentarProxima("O áudio “" + rotuloAtual(indice) + "” falhou.");
        });
        player.loadSource(url);
        player.attachMedia(video);
      } else if (video.canPlayType("application/vnd.apple.mpegurl")) {
        video.src = url;
        video.addEventListener("error", () => tentarProxima("O áudio “" + rotuloAtual(indice) + "” falhou."), { once: true });
        const p = video.play();
        if (p && typeof p.catch === "function") p.catch(() => { /* autoplay bloqueado */ });
      } else {
        mostrarAviso("Este navegador não toca vídeo HLS", "Tente abrir o site no Chrome para Android ou em outro navegador.");
      }
      if (automatico) video.scrollIntoView({ behavior: "smooth", block: "center" });
    }

    async function carregarEpisodio(n, opcoes = {}) {
      if (!animeAtual) return;
      if (!Number.isInteger(n) || n < 1) { mostrarToast("Número de episódio inválido.", "erro"); return; }
      salvarProgressoAgora();
      limparTimerProximo();
      epAtual = n;
      const inputEp = $(".episodios-busca input", conteudo);
      if (inputEp) inputEp.value = String(n);
      $$(".ep-btn", conteudo).forEach((b) => b.classList.toggle("ativo", Number(b.dataset.ep) === n));
      playerTitulo.textContent = "Episódio " + n;
      streamsAtuais = [];
      streamsRotulos = [];
      streamIdx = -1;
      selectFonte.hidden = true;
      selectFonte.replaceChildren();
      limparQualidade();
      destruirPlayer();
      mostrarAviso("Buscando fontes...", "Isso pode levar alguns segundos.");
      const seq = animeSeq;
      try {
        const url = "/anime/" + encodeURIComponent(animeAtual.id) + "/episode/" + n + "/streams";
        const resp = await fetch(url, { headers: { Accept: "application/json" } });
        if (seq !== animeSeq || epAtual !== n) return;
        if (!resp.ok) throw new Error("HTTP " + resp.status);
        const data = await resp.json();
        if (seq !== animeSeq || epAtual !== n) return;
        streamsAtuais = ordenarStreams(data.streams);
        if (!streamsAtuais.length) {
          mostrarAviso("Nenhuma fonte para o episódio " + n, "As fontes podem ainda não ter este episódio. Tente outro ou volte mais tarde.");
          return;
        }
        streamsRotulos = rotulosAudio(streamsAtuais);
        selectFonte.replaceChildren(...streamsAtuais.map((s, i) => h("option", { value: String(i) }, streamsRotulos[i])));
        selectFonte.hidden = streamsAtuais.length < 2;
        video.dataset.ep = String(n);
        const salvo = acharProgresso(animeAtual.id);
        const inicioInformado = Number(opcoes.inicio);
        inicioPendente = Number.isFinite(inicioInformado) && inicioInformado > 0
          ? inicioInformado
          : (salvo && salvo.ep === n ? Math.max(0, Number(salvo.tempo) || 0) : 0);
        tocarStream(indiceAudioPreferido(streamsAtuais), Boolean(opcoes.auto));
      } catch (_) {
        if (seq === animeSeq && epAtual === n) {
          mostrarAviso("Não foi possível buscar as fontes", "Verifique sua conexão e tente novamente.");
        }
      }
    }

    function escolherEpisodio(n, opcoes = {}) {
      carregarEpisodio(n, opcoes);
      areaPlayer.scrollIntoView({ behavior: "smooth", block: "start" });
    }

    btnAssistir.addEventListener("click", () => escolherEpisodio(epInicial, { inicio: tempoInicial }));

    // ---- Lista de episódios ----
    const total = Number.isFinite(Number(a.episodes)) && Number(a.episodes) > 0 ? Number(a.episodes) : null;
    const inputEp = h("input", {
      type: "number", min: "1", max: total ? String(total) : "9999", value: "1",
      "aria-label": "Número do episódio", inputmode: "numeric",
    });
    const formEp = h("form", { class: "episodios-busca" },
      h("label", { for: "ep-numero" }, "Ep."), inputEp,
      h("button", { class: "btn btn-ghost btn-pequeno", type: "submit" }, "Assistir")
    );
    inputEp.id = "ep-numero";
    formEp.addEventListener("submit", (ev) => {
      ev.preventDefault();
      const n = parseInt(inputEp.value, 10);
      if (!Number.isInteger(n) || n < 1 || (total && n > total)) {
        mostrarToast(total ? "Escolha um episódio entre 1 e " + total + "." : "Escolha um número de episódio válido.", "erro");
        return;
      }
      escolherEpisodio(n);
    });

    let gradeEp = null;
    if (total && total <= 60) {
      gradeEp = h("div", { class: "episodios-grade" },
        Array.from({ length: total }, (_, i) => i + 1).map((n) =>
          h("button", { class: "ep-btn" + (ehVisto(a.id, n) ? " visto" : ""), type: "button", "data-ep": String(n), "aria-label": "Episódio " + n + (ehVisto(a.id, n) ? " (visto)" : "") }, String(n))
        )
      );
      gradeEp.addEventListener("click", (ev) => {
        const btn = ev.target.closest(".ep-btn");
        if (btn) escolherEpisodio(Number(btn.dataset.ep));
      });
    }
    const secaoEpisodios = h("section", { class: "episodios", "aria-label": "Episódios" },
      h("div", { class: "episodios-topo" },
        h("h2", {}, total ? "Episódios (" + total + ")" : "Episódios"),
        formEp
      ),
      !total ? h("p", { class: "comentarios-dica" }, "O total de episódios não foi informado. Digite o episódio que quer assistir.") : null,
      gradeEp
    );

    // ---- Comentários (salvos neste navegador; o servidor do chat vem depois) ----
    const secaoComentarios = montarComentarios(a);

    conteudo.append(
      h("button", { class: "btn-voltar", type: "button", onclick: () => { location.hash = "#/"; } }, "← Início"),
      cabecalho,
      areaPlayer,
      secaoEpisodios,
      secaoComentarios
    );

    function atualizarGradeVistos() {
      if (!gradeEp || !animeAtual) return;
      $$(".ep-btn", gradeEp).forEach((b) => {
        const n = Number(b.dataset.ep);
        const visto = ehVisto(animeAtual.id, n);
        b.classList.toggle("visto", visto);
        b.setAttribute("aria-label", "Episódio " + n + (visto ? " (visto)" : ""));
      });
    }

    // ---- Eventos do vídeo: progresso, próximo episódio e marcação de vistos ----
    let ultimoSalvamento = 0;
    function epDoVideo() {
      const n = parseInt(video.dataset.ep || "", 10);
      return Number.isInteger(n) && n >= 1 ? n : null;
    }
    salvarProgressoAgora = () => {
      const ep = epDoVideo();
      if (!animeAtual || !ep) return;
      const t = Number(video.currentTime) || 0;
      const d = Number(video.duration) || 0;
      if (t < 1) return;
      if (d > 0 && t >= d * LIMIAR_FIM) return; // o fim é tratado no evento "ended"
      salvarProgresso(animeAtual, ep, t, d);
    };
    video.addEventListener("timeupdate", () => {
      const agora = Date.now();
      if (agora - ultimoSalvamento < 5000) return;
      ultimoSalvamento = agora;
      salvarProgressoAgora();
    });
    video.addEventListener("pause", () => salvarProgressoAgora());
    video.addEventListener("ended", () => {
      const ep = epDoVideo();
      if (!animeAtual || !ep) return;
      marcarVisto(animeAtual.id, ep);
      atualizarGradeVistos();
      video.dataset.ep = "";
      const prox = ep + 1;
      if (total && prox > total) {
        removerProgresso(animeAtual.id);
        mostrarToast("Você terminou este anime.");
        return;
      }
      salvarProgresso(animeAtual, prox, 0, 0);
      mostrarProxima(prox);
    });

    mostrarAviso("Escolha um episódio", "O vídeo aparece aqui quando você escolher um episódio.");
    if (acaoPendenteAnime && acaoPendenteAnime.id === a.id) {
      const acao = acaoPendenteAnime;
      acaoPendenteAnime = null;
      escolherEpisodio(acao.ep, { inicio: acao.inicio, auto: true });
    }
  }

  // ===================== Comentários =====================
  function lerComentarios(animeId) {
    const lista = lerConfig(CHAVES.comentarios + animeId, []);
    if (!Array.isArray(lista)) return [];
    return lista.filter((c) => c && typeof c.id === "string" && typeof c.texto === "string");
  }

  function formatarData(iso) {
    const d = new Date(iso);
    if (Number.isNaN(d.getTime())) return "";
    return d.toLocaleString("pt-BR", { day: "2-digit", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit" });
  }

  function montarComentarios(a) {
    const chave = CHAVES.comentarios + a.id;
    const listaEl = h("div", { class: "lista-comentarios" });
    const qtdeEl = h("span", { class: "comentarios-qtde" });

    const textarea = h("textarea", { placeholder: "Escreva um comentário...", "aria-label": "Seu comentário", maxlength: String(LIMITE_COMENTARIO) });
    const btnPublicar = h("button", { class: "btn btn-primario", type: "submit" }, "Publicar");
    const form = h("form", { class: "comentario-form" },
      avatarEl(perfil.nome, perfil.avatar, "avatar-md avatar-perfil"),
      h("div", { class: "comentario-campo" }, textarea, btnPublicar)
    );

    function comentarioEl(c) {
      const autor = c.autor && typeof c.autor.nome === "string" && c.autor.nome.trim() ? c.autor.nome.trim() : "Visitante";
      const avatar = c.autor && typeof c.autor.avatar === "string" ? c.autor.avatar : "";
      const btnApagar = h("button", { class: "comentario-apagar", type: "button", "aria-label": "Apagar comentário" }, "Apagar");
      btnApagar.addEventListener("click", () => {
        const restantes = lerComentarios(a.id).filter((x) => x.id !== c.id);
        if (gravarConfig(chave, restantes)) {
          renderLista();
          mostrarToast("Comentário apagado");
        }
      });
      return h("article", { class: "comentario" },
        avatarEl(autor, avatar, "avatar-md"),
        h("div", { class: "comentario-corpo" },
          h("div", { class: "comentario-autor" },
            h("strong", {}, autor),
            h("span", { class: "comentario-data" }, formatarData(c.criado_em))
          ),
          h("p", { class: "comentario-texto" }, c.texto)
        ),
        btnApagar
      );
    }

    function renderLista() {
      const lista = lerComentarios(a.id);
      qtdeEl.textContent = lista.length ? "(" + lista.length + ")" : "";
      if (!lista.length) {
        listaEl.replaceChildren(h("p", { class: "comentarios-vazio" }, "Ainda não há comentários. Seja a primeira pessoa a comentar."));
        return;
      }
      listaEl.replaceChildren(...lista.map(comentarioEl));
    }

    form.addEventListener("submit", (ev) => {
      ev.preventDefault();
      const texto = textarea.value.trim();
      if (!texto) {
        mostrarToast("Escreva um comentário antes de publicar.", "erro");
        textarea.focus();
        return;
      }
      const lista = lerComentarios(a.id);
      const novo = {
        id: "c_" + Date.now().toString(36) + Math.random().toString(36).slice(2, 8),
        texto: texto.slice(0, LIMITE_COMENTARIO),
        criado_em: new Date().toISOString(),
        autor: { nome: perfil.nome || PERFIL_PADRAO.nome, avatar: perfil.avatar || "" },
      };
      if (gravarConfig(chave, [novo, ...lista])) {
        textarea.value = "";
        renderLista();
        mostrarToast("Comentário publicado");
      }
    });

    textarea.addEventListener("keydown", (ev) => {
      if ((ev.ctrlKey || ev.metaKey) && ev.key === "Enter") {
        ev.preventDefault();
        if (typeof form.requestSubmit === "function") form.requestSubmit();
      }
    });

    renderLista();

    return h("section", { class: "comentarios", "aria-label": "Comentários" },
      h("div", { class: "comentarios-topo" }, h("h2", {}, "Comentários"), qtdeEl),
      h("p", { class: "comentarios-dica" }, "Os comentários ficam salvos neste navegador. Quando o servidor do chat estiver pronto, eles passam a ser compartilhados."),
      form,
      listaEl
    );
  }

  // ===================== Navegação (rotas pelo hash) =====================
  let rotaAtual = { secao: "", valor: "" };

  function mostrarView(nome) {
    $$(".view").forEach((v) => { v.hidden = v.id !== "view-" + nome; });
  }

  function lidarRota() {
    const bruto = location.hash.replace(/^#\/?/, "");
    const partes = bruto.split("/");
    const secao = partes[0] || "";
    const valor = partes.length > 1 ? decodeURIComponent(partes.slice(1).join("/")) : "";
    rotaAtual = { secao, valor };

    if (secao === "anime" && valor) {
      const m = valor.match(/^(.*)\/ep\/(\d+)$/);
      if (m) {
        const ep = parseInt(m[2], 10);
        const prog = acharProgresso(m[1]);
        const inicio = prog && prog.ep === ep ? Number(prog.tempo) || 0 : 0;
        abrirAnime(m[1], { ep, inicio });
      } else {
        abrirAnime(valor);
      }
    } else {
      // Saiu da página do anime: para o player e ignora respostas atrasadas.
      animeSeq++;
      if (salvarProgressoAgora) { salvarProgressoAgora(); salvarProgressoAgora = null; }
      acaoPendenteAnime = null;
      animeAtual = null;
      epAtual = null;
      streamsAtuais = [];
      streamIdx = -1;
      destruirPlayer();
      const conteudo = $("#anime-conteudo");
      if (conteudo) conteudo.replaceChildren();
      $("#anime-carregando").hidden = true;

      if (secao === "catalogo") {
        mostrarView("catalogo");
        let pagina = parseInt(valor, 10);
        if (!Number.isInteger(pagina) || pagina < 1) pagina = 1;
        carregarCatalogo(pagina);
      } else if (secao === "busca" && valor) {
        mostrarView("busca");
        $("#campo-busca").value = valor;
        carregarBusca(valor);
      } else if (secao === "favoritos") {
        mostrarView("favoritos");
        renderFavoritos();
      } else {
        mostrarView("home");
        carregarDiscover();
      }
    }
    window.scrollTo({ top: 0, behavior: "instant" });
  }

  // ===================== Eventos gerais =====================
  function configurarEventos() {
    $("#form-busca").addEventListener("submit", (ev) => {
      ev.preventDefault();
      clearTimeout(buscaTimer);
      const q = $("#campo-busca").value.trim();
      if (!q) { $("#campo-busca").focus(); return; }
      const destino = "#/busca/" + encodeURIComponent(q);
      if (location.hash === destino) carregarBusca(q);
      else location.hash = destino;
    });

    // Busca conforme digita, com uma pausa curta para não consultar a cada letra.
    let buscaTimer = null;
    $("#campo-busca").addEventListener("input", (ev) => {
      const q = ev.target.value.trim();
      clearTimeout(buscaTimer);
      if (q.length < 3) return;
      buscaTimer = setTimeout(() => {
        const destino = "#/busca/" + encodeURIComponent(q);
        if (location.hash === destino) {
          carregarBusca(q);
        } else {
          history.replaceState(null, "", destino);
          rotaAtual = { secao: "busca", valor: q };
          mostrarView("busca");
          carregarBusca(q);
        }
      }, 450);
    });

    window.addEventListener("pagehide", () => {
      if (salvarProgressoAgora) salvarProgressoAgora();
    });

    document.addEventListener("click", (ev) => {
      const voltar = ev.target.closest("[data-voltar]");
      if (voltar) { location.hash = "#/"; }
    });

    $("#btn-perfil").addEventListener("click", abrirPerfil);
    $("#campo-foto").addEventListener("change", async (ev) => {
      const arquivo = ev.target.files && ev.target.files[0];
      ev.target.value = "";
      if (!arquivo) return;
      if (!arquivo.type.startsWith("image/")) { mostrarToast("Escolha um arquivo de imagem.", "erro"); return; }
      if (arquivo.size > 8 * 1024 * 1024) { mostrarToast("A imagem é muito grande. Use uma foto de até 8 MB.", "erro"); return; }
      try {
        avatarRascunho = await redimensionarImagem(arquivo, 256);
        atualizarPreviewPerfil();
      } catch (_) {
        mostrarToast("Não foi possível ler essa imagem. Tente outra foto.", "erro");
      }
    });
    $("#btn-remover-foto").addEventListener("click", () => {
      avatarRascunho = "";
      atualizarPreviewPerfil();
    });
    $("#campo-nome").addEventListener("input", atualizarPreviewPerfil);
    $("#btn-cancelar-perfil").addEventListener("click", () => $("#dlg-perfil").close());
    $("#form-perfil").addEventListener("submit", (ev) => {
      ev.preventDefault();
      const nomeDigitado = $("#campo-nome").value.trim().slice(0, 30);
      perfil = { nome: nomeDigitado || PERFIL_PADRAO.nome, avatar: avatarRascunho || "" };
      if (gravarConfig(CHAVES.perfil, perfil)) {
        atualizarPerfilUI();
        $("#dlg-perfil").close();
        mostrarToast("Perfil salvo");
      }
    });
    // Clicar fora da janela de perfil fecha.
    $("#dlg-perfil").addEventListener("click", (ev) => {
      if (ev.target === $("#dlg-perfil")) $("#dlg-perfil").close();
    });

    window.addEventListener("hashchange", lidarRota);
  }

  // ===================== Início =====================
  function iniciar() {
    perfil = limparPerfil(lerConfig(CHAVES.perfil, PERFIL_PADRAO));
    favoritos = limparFavoritos(lerConfig(CHAVES.favoritos, []));
    progresso = limparProgresso(lerConfig(CHAVES.progresso, []));
    vistos = limparVistos(lerConfig(CHAVES.vistos, {}));
    const audioInicial = lerConfig(CHAVES.audio, "");
    audioPreferido = typeof audioInicial === "string" ? audioInicial : "";
    atualizarContadorFavoritos();
    atualizarPerfilUI();
    configurarEventos();
    lidarRota();
  }

  iniciar();
})();
