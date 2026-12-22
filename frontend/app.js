// Assistant Secours IA - PWA sans framework.
// Le texte des consignes vient de l'API, qui le lit dans les fiches validées.
// Ce fichier n'affiche aucune consigne médicale : seulement l'interface.
"use strict";

// --------------------------------------------------------------------------- langues
// Seul le français est rempli pour l'instant : les autres langues reprennent le français
// tant que les traductions de l'interface n'ont pas été relues par un locuteur natif.
const LANGUES = {
  fr: { dir: "ltr", lang: "fr" },
  ar: { dir: "rtl", lang: "ar" },
  darija: { dir: "rtl", lang: "ar-MA" },
  ber: { dir: "ltr", lang: "zgh" },
};
const TEXTES = {
  fr: {
    appel: "Appelez maintenant, téléphone en haut-parleur",
    pompiers: "Protection Civile",
    mobile: "Depuis un mobile",
    langue: "Langue",
    position: "Votre position",
    gps_attente: "Recherche de la position…",
    gps_ok: "Dictez ces coordonnées au régulateur du 141.",
    gps_refus: "Position refusée. Donnez un repère connu au régulateur.",
    gps_absent: "Position indisponible. Donnez un repère connu au régulateur.",
    decrire_titre: "Décrivez la situation",
    decrire: "Que se passe-t-il ? Écrivez quelques mots.",
    placeholder: "Ex. : il est tombé, il ne répond pas",
    votre_message: "Votre message",
    envoyer: "Envoyer",
    bilan: "Bilan",
    nouvelle: "Nouvelle urgence",
    bilan_titre: "Bilan à lire au 141",
    fermer: "Fermer",
    non_valide: "Fiche non validée : texte provisoire",
    etape: "Consigne",
    question: "Question",
    avertissement: "Prototype étudiant : ce n'est pas un dispositif médical. En cas d'urgence, appelez le 141.",
    fin: "Dernière étape",
    repli: "Appel urgent",
    source: "Source",
    page: "p.",
    hors_ligne: "Connexion perdue. Appelez le 141.",
    attente: "Un instant…",
    OUI: "Oui",
    NON: "Non",
    RESPIRE: "Il respire",
    NE_RESPIRE_PAS: "Il ne respire pas",
    SAIGNE: "Ça saigne",
    SUIVANT: "Suivant",
  },
};

const etat = { jeton: null, langue: "fr" /* autres langues : à venir */, gps: null, gpsEnvoye: 0, gpsMessage: "gps_attente" };
const $ = (id) => document.getElementById(id);
const t = (cle) => (TEXTES[etat.langue] && TEXTES[etat.langue][cle]) || TEXTES.fr[cle] || cle;

function appliquerLangue() {
  const conf = LANGUES[etat.langue] || LANGUES.fr;
  document.documentElement.lang = conf.lang;
  document.documentElement.dir = conf.dir;
  document.documentElement.dataset.langue = etat.langue;
  document.querySelectorAll("[data-i18n]").forEach((el) => { el.textContent = t(el.dataset.i18n); });
  document.querySelectorAll("[data-i18n-placeholder]").forEach((el) => { el.placeholder = t(el.dataset.i18nPlaceholder); });
  $("langue").value = etat.langue;
  afficherAideGps();
}

function afficherAideGps() {
  const precision = etat.gps && etat.gpsMessage === "gps_ok" ? ` (± ${etat.gps.precision} m)` : "";
  $("gps-aide").textContent = t(etat.gpsMessage) + precision;
}

// --------------------------------------------------------------------------- API
async function appeler(chemin, options = {}, reessai = true) {
  const entetes = { "Content-Type": "application/json" };
  if (etat.jeton) entetes.Authorization = `Bearer ${etat.jeton}`;
  const reponse = await fetch(`/api${chemin}`, { ...options, headers: entetes });
  if (reponse.status === 401 && reessai && chemin !== "/session") {
    await ouvrirSession();
    return appeler(chemin, options, false);
  }
  if (!reponse.ok) throw new Error(`HTTP ${reponse.status}`);
  return reponse.status === 204 ? null : reponse.json();
}

async function ouvrirSession() {
  const donnees = await appeler("/session", {
    method: "POST",
    body: JSON.stringify({ lang: etat.langue, gps: etat.gps, decalage_minutes: -new Date().getTimezoneOffset() }),
  });
  etat.jeton = donnees.jeton;
}

// --------------------------------------------------------------------------- affichage
function afficherErreur(message) {
  $("erreur").textContent = message || "";
  $("erreur").hidden = !message;
}

function occupe(oui) {
  document.querySelectorAll("button, input, select").forEach((el) => {
    if (el.id !== "langue" && el.id !== "bouton-bilan") el.disabled = oui;
  });
}

function afficherConsigne(c) {
  const bloc = $("consigne");
  bloc.classList.toggle("repli", c.type === "repli");
  $("consigne-etiquette").textContent = c.type === "repli" ? t("repli") : c.fin ? t("fin") : c.question ? t("question") : t("etape");
  const texte = $("consigne-texte");
  texte.textContent = c.texte; // textContent : jamais de HTML injecté
  texte.dir = LANGUES[c.lang] ? LANGUES[c.lang].dir : "auto";
  $("consigne-source").textContent = c.source
    ? `${t("source")} : ${c.source.organisme}, ${c.source.document}, ${t("page")} ${c.page}, v${c.version}`
    : "";
  $("consigne-statut").hidden = c.status === "VALIDE";

  const zone = $("reponses");
  zone.replaceChildren();
  c.reponses.forEach((etiquette) => {
    const bouton = document.createElement("button");
    bouton.type = "button";
    bouton.className = "bouton";
    bouton.textContent = (c.libelles && c.libelles[etiquette]) || t(etiquette);
    bouton.addEventListener("click", () => envoyer({ etiquette }));
    zone.appendChild(bouton);
  });
  $("saisie").hidden = c.fin;
  if (c.fin) afficherBilan();
}

async function envoyer(contenu) {
  afficherErreur("");
  occupe(true);
  const ancien = $("consigne-texte").textContent;
  $("consigne-texte").textContent = t("attente");
  try {
    if (!etat.jeton) await ouvrirSession();
    const donnees = await appeler("/message", {
      method: "POST",
      body: JSON.stringify({ ...contenu, lang: etat.langue, gps: etat.gps }),
    });
    afficherConsigne(donnees.consigne);
  } catch (erreur) {
    $("consigne-texte").textContent = ancien;
    afficherErreur(t("hors_ligne"));
  } finally {
    occupe(false);
  }
}

async function afficherBilan() {
  try {
    if (!etat.jeton) await ouvrirSession();
    const bilan = await appeler("/bilan");
    $("bilan-texte").textContent = bilan.texte;
    $("bilan").hidden = false;
    $("bilan").scrollIntoView({ behavior: "smooth", block: "start" });
  } catch (erreur) {
    afficherErreur(t("hors_ligne"));
  }
}

// Écran d'accueil de la zone consigne (hors data-i18n : changer de langue ne doit jamais
// effacer une consigne en cours).
function accueil() {
  $("consigne-etiquette").textContent = t("decrire_titre");
  $("consigne-texte").textContent = t("decrire");
}

function reinitialiser() {
  etat.jeton = null;
  accueil();
  $("bilan").hidden = true;
  $("saisie").hidden = false;
  $("consigne").classList.remove("repli");
  $("consigne-source").textContent = "";
  $("consigne-statut").hidden = true;
  $("reponses").replaceChildren();
  appliquerLangue();
  ouvrirSession().catch(() => afficherErreur(t("hors_ligne")));
}

// --------------------------------------------------------------------------- GPS
function suivrePosition() {
  if (!("geolocation" in navigator)) {
    $("coords").textContent = "—";
    etat.gpsMessage = "gps_absent";
    afficherAideGps();
    return;
  }
  navigator.geolocation.watchPosition(
    (pos) => {
      etat.gps = { lat: pos.coords.latitude, lon: pos.coords.longitude, precision: Math.round(pos.coords.accuracy) };
      $("coords").textContent = `${etat.gps.lat.toFixed(5)}, ${etat.gps.lon.toFixed(5)}`;
      etat.gpsMessage = "gps_ok";
      afficherAideGps();
      const maintenant = Date.now();
      if (etat.jeton && maintenant - etat.gpsEnvoye > 15000) {
        etat.gpsEnvoye = maintenant;
        appeler("/position", { method: "POST", body: JSON.stringify(etat.gps) }).catch(() => {});
      }
    },
    (erreur) => {
      $("coords").textContent = "—";
      etat.gpsMessage = erreur.code === erreur.PERMISSION_DENIED ? "gps_refus" : "gps_absent";
      afficherAideGps();
    },
    { enableHighAccuracy: true, maximumAge: 10000, timeout: 20000 },
  );
}

// --------------------------------------------------------------------------- démarrage
$("saisie").addEventListener("submit", (e) => {
  e.preventDefault();
  const champ = $("saisie-texte");
  const texte = champ.value.trim();
  if (!texte) return;
  champ.value = "";
  envoyer({ texte });
});
$("bouton-bilan").addEventListener("click", afficherBilan);
$("bouton-fermer-bilan").addEventListener("click", () => { $("bilan").hidden = true; });
$("bouton-nouveau").addEventListener("click", reinitialiser);
$("langue").addEventListener("change", (e) => {
  etat.langue = e.target.value;
  localStorage.setItem("langue", etat.langue);
  appliquerLangue();
});

appliquerLangue();
accueil();
suivrePosition();
ouvrirSession().catch(() => afficherErreur(t("hors_ligne")));
if ("serviceWorker" in navigator) navigator.serviceWorker.register("/sw.js").catch(() => {});
