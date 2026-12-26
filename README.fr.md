<p align="center">
  <a href="README.md">English</a> · <a href="README.zh-CN.md">简体中文</a> · <b>Français</b> · <a href="README.es.md">Español</a>
</p>

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/brand/wordmark-on-dark.svg">
    <img alt="Reelfold" src="docs/brand/wordmark-on-light.svg" width="340">
  </picture>
</p>

<p align="center"><b>Reelfold · Logiciel de montage vidéo gratuit pour Mac</b><br>
Visionnez vos plans un à un. À partir de votre sélection, préparez des vidéos sous-titrées pour YouTube, TikTok et d’autres plateformes.</p>

<p align="center">
  <a href="https://github.com/zyziyun/reelfold/releases/latest">Mac et version préliminaire Windows</a> ·
  <a href="https://reelfold.com/fr/demo/">Démo de 30 secondes</a> ·
  <a href="https://reelfold.com/docs/fr/">Documentation</a> ·
  <a href="https://reelfold.com/fr/">Site</a> ·
  <a href="docs/PRESS_KIT.md">Kit média</a> ·
  <a href="LICENSE">Licence</a>
</p>

<p align="center">
  <a href="https://reelfold.com/fr/?utm_source=github&amp;utm_medium=readme&amp;utm_campaign=organic-discovery#tour">
    <img src="apps/site/public/media/tour-review.jpg" alt="Dans Reelfold, trois plans à gauche, une coupe sur la piste et les photos à joindre à droite" width="840">
  </a><br>
  <a href="https://reelfold.com/fr/?utm_source=github&amp;utm_medium=readme&amp;utm_campaign=organic-discovery#tour"><b>▶ Voir le dérushage en 20 secondes</b></a> ·
  <a href="https://reelfold.com/docs/fr/app/review-footage/">Guide pas à pas</a>
</p>

<p align="center">⭐ Si Reelfold vous aide à monter vos vidéos, <a href="https://github.com/zyziyun/reelfold">donnez-lui une étoile sur GitHub</a> !</p>

## Passez au plan suivant pendant le rendu

1. Ouvrez **Accueil → Dérushage** et sélectionnez vos vidéos et photos, y compris au format HEIC. Chaque plan a sa propre liste de retouches.
2. À 0:13, faites une pause et dites ou écrivez « Coupe le début jusqu’ici ». Reprenez la lecture. Pour afficher une photo à droite pendant trois secondes, ajoutez une note et glissez la photo dessus.
3. Cliquez sur une suggestion pour voir le passage concerné. Acceptez-la, modifiez-la ou écartez-la. Le rendu commence quand vous cliquez sur **Traiter et continuer**.
4. Passez au plan suivant. Comparez chaque résultat à l’original, affinez le montage ou enregistrez les versions retenues dans des fichiers séparés. Vous pourrez les réunir dans un nouveau brouillon.

## Des rushes au calendrier de publication

- **Montage par lots.** Préparez une semaine de vidéos courtes à partir d’un cours, tirez des extraits d’un podcast ou montez un carnet de voyage. Vous pouvez aussi partir d’une capture d’écran vidéo ou de notes.
- **Transcription et sous-titres.** Coupez les silences, corrigez le texte et préparez des versions en anglais et en chinois. Enregistrez-vous avec un prompteur ou ajoutez une voix off.
- **Image et son.** Suivez le sujet en format vertical, repérez les scintillements et atténuez le bruit de fond. Montez au rythme de la musique avec 52 morceaux sous licence CC0.
- **Export pour 20 plateformes.** Comparez le cadrage d’une vidéo YouTube et d’un Short. Vérifiez les sous-titres, les miniatures et les marges, ou exportez le montage vers Premiere Pro, DaVinci Resolve ou CapCut.
- **Publication.** Programmez vos vidéos YouTube via l’API officielle. Sur les sites compatibles, Reelfold préremplit le formulaire que vous vérifiez avant de publier.

![Face caméra · extraits de cours · récit photo · vlog rythmé · podcast masqué · vidéo explicative](docs/demos/strip.jpg)

[Créer plusieurs vidéos](https://reelfold.com/docs/fr/guides/several-videos/) ·
[Enregistrer l’écran](https://reelfold.com/docs/fr/guides/recording/) ·
[Partager une expérience](https://github.com/zyziyun/reelfold/discussions/new?category=show-and-tell) ·
[Poser une question](https://github.com/zyziyun/reelfold/discussions/new?category=q-a)

## Installation

[Téléchargez la dernière version](https://github.com/zyziyun/reelfold/releases/latest). Pour Mac avec puce Apple, choisissez le DMG signé et notarié. La version préliminaire pour Windows x64 est fournie sans signature. Vous pouvez aussi [compiler l’application Mac](https://reelfold.com/docs/fr/start/install-mac/).

**Skill Claude Code** · Installez le même moteur de montage sous le nom `video-studio`.

```bash
git clone https://github.com/zyziyun/reelfold ~/.claude/skills/video-studio
~/.claude/skills/video-studio/install.sh
cp ~/.claude/skills/video-studio/persona.example.yaml ~/.claude/skills/video-studio/persona.local.yaml
```

Le montage et le rendu se font en local. Utilisez Claude Code, Codex, un autre agent ACP, votre clé API ou un modèle local. Les services d’IA en ligne reçoivent les données nécessaires à leur tâche et peuvent facturer leur utilisation.

## Exemples de consignes

| Vous voulez | Dites par exemple |
|---|---|
| Ajouter une photo à cet instant | « Affiche cette photo à droite pendant trois secondes. » Glissez la photo sur la note. |
| Plusieurs vidéos d’une carte | « Fais plusieurs vidéos avec ma carte DJI, chacune avec son thème, pour YouTube et Instagram » |
| Reprendre une vidéo finie | « Voici la vidéo de la semaine dernière : resserre le début, nouvelle couverture, et une version verticale pour TikTok » |
| Un face caméra bien serré | « Retire les pauses, les tics de langage et les répétitions, accélère à 1,1×, ajoute des sous-titres et une barre de progression, exporte pour TikTok et Shorts » |
| Un cours en extraits verticaux | « Découpe ce cours de 70 minutes en 3 épisodes verticaux, une idée par épisode, zoome sur le code, avec couvertures et textes de publication » |
| Un extrait de podcast | « Trouve la meilleure minute de ce podcast Zoom, masque le visage et le nom de l'invité, en vertical » |
| Un vlog de voyage rythmé | « Fais un vlog rapide, calé sur le rythme, avec ces photos et vidéos de Disneyland : jours, lieux, effets sonores, 9:16 » |
| Une vidéo, plusieurs plateformes | « Exporte-la pour Instagram Reels, TikTok et YouTube Shorts, chacune avec ses zones de sécurité et son volume » |

[Autres exemples](https://reelfold.com/docs/fr/examples/)

## En savoir plus

[Premiers pas](https://reelfold.com/docs/fr/start/what-is-reelfold/) ·
[Guides](https://reelfold.com/docs/fr/guides/talking-head/) ·
[Concepts](https://reelfold.com/docs/fr/concepts/projects/) ·
[Référence](https://reelfold.com/docs/fr/reference/) ·
[Dépannage](https://reelfold.com/docs/fr/help/troubleshooting/) ·
[Contribuer](https://reelfold.com/docs/fr/contributing/)

## Licence

Tout le monde peut utiliser gratuitement l’application officielle, le moteur et le skill, y compris pour des vidéos rémunérées. La réutilisation du code et le partage de versions modifiées sont permis à des fins non commerciales. Le développement commercial et les services de montage en ligne commerciaux exigent une autorisation écrite. Les droits accordés auparavant sous licence MIT restent valables. [Reelfold Community License 1.0](LICENSE)

Les polices et les
modèles sont téléchargés à l'installation sous leurs propres licences (SIL OFL 1.1, Apache-2.0). Les workflows
HTML-vers-vidéo reposent sur [HyperFrames](https://hyperframes.heygen.com).

Anciennement **video-studio** (le skill et le moteur) et **Daycut** (l'application). Les installations existantes dans
`~/.claude/skills/video-studio` continuent de fonctionner ; pointez-les vers la nouvelle adresse avec
`git -C ~/.claude/skills/video-studio remote set-url origin https://github.com/zyziyun/reelfold`.
