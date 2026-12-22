
## Méthode retenue : (b) similarité, pour le français seulement

1. En français, elle est plus exacte que le LLM, montre moins de mauvaises fiches et répond bien plus vite. On peut aussi montrer la phrase d'exemple qui a décidé.
2. En darija, **aucune des deux méthodes n'est utilisable**. La similarité s'abstient presque toujours : elle ne guide pas, mais elle renvoie au 141. Le LLM, lui, affiche une mauvaise fiche pour 16 messages réels sur 20 : il répond « inconscience » à 17 d'entre eux, donc ses quelques bonnes réponses ne prouvent rien.
3. L'application est en français : elle garde le seuil 0.64, réglé sur les seuls messages français avant ce calcul. Le seuil 0.551 ci-dessus, réglé sur le français et la darija ensemble, ouvre plus de mauvaises fiches en français (3 au lieu de 1) et laisse passer plus de pièges (4 au lieu de 2).

Les phrases d'exemple en darija existent, mais elles ne sont pas encore relues, donc pas utilisées. Leur effet est non mesuré.
