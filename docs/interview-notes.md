# Notes d'entretien

Dix questions probables, avec des réponses courtes. Chaque chiffre vient du code ou de [eval/report.md](../eval/report.md).

**Le projet en une phrase :** un assistant de premiers secours où l'IA reconnaît la situation, mais n'écrit jamais la consigne.

<!-- Chiffres provisoires (français synthétique) : à mettre à jour après le calcul final. -->

## 1. Pourquoi ne pas laisser le LLM répondre directement ?

Parce qu'il peut inventer un geste dangereux avec assurance. Ici, l'IA ne fait que choisir une étiquette dans une liste fermée. Le texte affiché est lu dans une fiche tirée des guidelines ERC, RCUK et IFRC 2025, avec la page.

## 2. Comment prouvez-vous qu'aucun texte inventé n'est affiché ?

Juste avant l'envoi, `verifier_sortie` compare le texte, les boutons, la source et la version à ceux de la fiche. Au moindre écart, l'app affiche « Appelez le 141 ». Les tests modifient la base, simulent un modèle hostile, envoient 12 messages pièges et 300 entrées aléatoires. Ces tests ont révélé une vraie faille : le bilan pouvait afficher des mots écrits par le modèle. Maintenant, seuls les mots présents dans le message du témoin sont gardés.

## 3. Pourquoi la similarité plutôt qu'un LLM pour reconnaître le scénario ?

Je les ai comparés sur 35 messages. La similarité a 91 % d'exactitude, contre 80 % pour `qwen2.5:3b`. Elle affiche 1 mauvaise fiche contre 7, et répond en 0,22 s en moyenne contre 10,70 s, sur un PC sans carte graphique. En contrepartie, elle renvoie au 141 pour 2 vraies urgences sur 30 ; le LLM, jamais.

## 4. Comment avez-vous choisi le seuil de confiance ?

Il est réglé sur 21 messages réservés à cela, et les scores portent sur 35 autres. Le script teste les seuils possibles et garde celui qui donne le plus de bonnes décisions : 0,64. À égalité, il prend le plus haut, car renvoyer au 141 est moins grave que se tromper de fiche.

## 5. Quelles sont les faiblesses de votre évaluation ?

Le jeu est petit : un message vaut presque 3 points. Les messages sont synthétiques, et leur auteur a aussi écrit les phrases d'exemple, ce qui avantage la similarité. C'est pourquoi le rapport prévoit une catégorie séparée pour des messages écrits par une humaine sans voir les exemples. Elle n'est pas encore mesurée.

## 6. À quoi sert LangGraph ici ?

À garder l'état de la conversation (fiche, étape, réponses) et à enchaîner des nœuds fixes : classer, avancer, afficher. Ce n'est pas un agent libre : la fiche YAML décide de la suite, pas le modèle. Une fiche peut mener à une autre, par exemple d'un AVC vers l'inconscience, puis vers l'arrêt cardiaque.

## 7. Et à quoi sert Qdrant ?

À deux choses. Pour reconnaître le scénario, il cherche la phrase d'exemple la plus proche du message. Pour afficher une consigne, il fait une lecture exacte par scénario, étape et langue : une recherche par similarité pourrait renvoyer l'étape voisine.

## 8. Comment protégez-vous les données et l'API ?

Tout tourne en local, sur un réseau Docker sans accès à Internet. Presidio masque noms, téléphones et e-mails avant le traitement ; les adresses postales ne le sont pas, c'est une limite connue. Côté API : HTTPS avec Caddy, jeton JWT par session et limite de débit par adresse IP.

## 9. Que se passe-t-il si un composant tombe en panne ?

L'app renvoie au 141. Si Ollama ou Qdrant ne répond pas, ou si la sortie du modèle est invalide, le résultat devient INCONNU, donc le repli. Les numéros d'urgence sont dans la page elle-même : ils s'affichent sans l'IA.

## 10. Que feriez-vous avant une vraie mise en service ?

D'abord, faire valider les fiches par des professionnels de santé : elles sont encore marquées NON_VALIDE. Ensuite, évaluer sur de vrais messages, en français et en darija. Enfin, traiter les messages vagues : 2 pièges ambigus sur 12 ouvrent une fiche au lieu du 141.

---

**Si on demande la part de chacun :** le projet a commencé à quatre (Équipe 14, ENSA Tanger : Aya Achi, Anass Ait Lahcen, Yasser Riak, Youmna Ziat), puis Aya Achi l'a continué et finalisé. Dites aussi avec vos mots ce que vous avez fait vous-même et quels outils vous ont aidée.
