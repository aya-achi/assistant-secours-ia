# Notes d'entretien

Dix questions probables, avec des réponses courtes. Chaque chiffre vient du code ou de [eval/report.md](../eval/report.md).

**Le projet en une phrase :** un assistant de premiers secours où l'IA reconnaît la situation, mais n'écrit jamais la consigne.

## 1. Pourquoi ne pas laisser le LLM répondre directement ?

Parce qu'il peut inventer un geste dangereux avec assurance. Ici, l'IA ne fait que choisir une étiquette dans une liste fermée. Le texte affiché est lu dans une fiche tirée des guidelines ERC, RCUK et IFRC 2025, avec la page.

## 2. Comment prouvez-vous qu'aucun texte inventé n'est affiché ?

Juste avant l'envoi, `verifier_sortie` compare le texte, les boutons, la source et la version à ceux de la fiche. Au moindre écart, l'app affiche « Appelez le 141 ». Les tests modifient la base, simulent un modèle hostile, envoient 12 messages pièges et 300 entrées aléatoires. Ces tests ont révélé une vraie faille : le bilan pouvait afficher des mots écrits par le modèle. Maintenant, seuls les mots présents dans le message du témoin sont gardés.

## 3. Pourquoi la similarité plutôt qu'un LLM pour reconnaître le scénario ?

Je les ai comparés. Sur 35 messages français synthétiques, la similarité a 91 % d'exactitude, contre 80 % pour `qwen2.5:3b`. Avec le seuil de l'app, elle affiche 1 mauvaise fiche contre 7. Elle répond en 0,17 s en moyenne contre 10,18 s, sur un PC sans carte graphique. Elle est aussi explicable : je peux montrer la phrase d'exemple qui a décidé.

## 4. Comment avez-vous choisi le seuil de confiance ?

Il est réglé sur des messages réservés à cela, jamais sur les messages notés. Le script garde le seuil qui donne le plus de bonnes décisions ; à égalité, le plus haut, car renvoyer au 141 est moins grave que se tromper de fiche. Réglé sur 21 messages français, il vaut 0,64 : c'est celui de l'app. En ajoutant 14 messages de darija au réglage, il descend à 0,551 et devient moins sûr en français : 3 mauvaises fiches au lieu de 1. J'ai donc gardé 0,64, puisque l'app est en français.

## 5. Que donne votre évaluation sur de vrais messages, et quelles sont ses faiblesses ?

Mal, et c'est le résultat le plus instructif. J'ai testé 20 messages réels, tous en darija avec des lettres latines. La similarité en reconnaît 2 sur 20 et renvoie presque tout au 141. Le LLM en reconnaît 4 sur 20, mais affiche 16 mauvaises fiches : il répond « inconscience » à 17 messages. Aucune des deux méthodes n'est utilisable en darija, donc l'app reste en français.

Les faiblesses : le jeu est petit, les messages réels viennent d'une seule personne, et je n'ai pas de messages réels en français. Les phrases d'exemple étaient seulement en français ; l'effet d'exemples en darija n'est pas mesuré.

## 6. À quoi sert LangGraph ici ?

À garder l'état de la conversation (fiche, étape, réponses) et à enchaîner des nœuds fixes : classer, avancer, afficher. Ce n'est pas un agent libre : la fiche YAML décide de la suite, pas le modèle. Une fiche peut mener à une autre, par exemple d'un AVC vers l'inconscience, puis vers l'arrêt cardiaque.

## 7. Et à quoi sert Qdrant ?

À deux choses. Pour reconnaître le scénario, il cherche la phrase d'exemple la plus proche du message. Pour afficher une consigne, il fait une lecture exacte par scénario, étape et langue : une recherche par similarité pourrait renvoyer l'étape voisine.

## 8. Comment protégez-vous les données et l'API ?

Tout tourne en local, sur un réseau Docker sans accès à Internet. Presidio masque noms, téléphones et e-mails avant le traitement ; les adresses postales ne le sont pas, c'est une limite connue. Côté API : HTTPS avec Caddy, jeton JWT par session et limite de débit par adresse IP.

## 9. Que se passe-t-il si un composant tombe en panne ?

L'app renvoie au 141. Si Ollama ou Qdrant ne répond pas, ou si la sortie du modèle est invalide, le résultat devient INCONNU, donc le repli. Les numéros d'urgence sont dans la page elle-même : ils s'affichent sans l'IA.

## 10. Que feriez-vous avant une vraie mise en service ?

D'abord, faire valider les fiches par des professionnels de santé : elles sont encore marquées NON_VALIDE. Ensuite, améliorer la darija : ajouter des phrases d'exemple relues, puis mesurer à nouveau sur des messages réels nouveaux, écrits par plusieurs personnes. Enfin, traiter les messages vagues : 2 pièges ambigus sur 12 ouvrent une fiche au lieu du 141.

---

**Si on demande la part de chacun :** le projet a commencé à quatre (Équipe 14, ENSA Tanger : Aya Achi, Anass Ait Lahcen, Yasser Riak, Youmna Ziat), puis Aya Achi l'a continué et finalisé. Dites aussi avec vos mots ce que vous avez fait vous-même et quels outils vous ont aidée.
