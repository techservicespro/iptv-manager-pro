# IPTV Manager Pro V1.2

Mise à jour depuis V1.1 uniquement. Copier app.py, update-v12.sh, rollback-v12.sh et README-V12.md dans le dépôt existant. Ne pas relancer install.sh.

Sur le VPS : `cd ~/iptv-manager-pro`, `git pull --ff-only origin main`, `sudo bash update-v12.sh`. Noter le chemin de sauvegarde affiché. Vérifier `sudo systemctl is-active iptv-manager` et `curl https://tv.techservicespro.xyz/health`.

Dans la console, Gérer les playlists > Créer. Cocher les chaînes, définir leur ordre numérique, enregistrer. Ajouter une catégorie est une sélection ponctuelle. Une chaîne peut appartenir à plusieurs listes. Copier le lien privé depuis la page des listes. Ne pas partager les jetons. Renouveler un jeton invalide l'ancien lien de cette liste. Désactiver une liste bloque ses futures requêtes, pas une lecture déjà redirigée.

Associer une URL GitHub Raw publique à une liste pour importer ses chaînes au prochain cycle (environ 5 min). Synchronisation additive : retirer une chaîne du dépôt ne la supprime pas; décocher une chaîne liée à un flux peut la réintroduire au prochain cycle. Dissocier le flux avant de retirer une chaîne durablement. Dissocier ne supprime ni les chaînes ni la source globale. Les chaînes manuelles identiques sont réutilisées. Limite héritée : 100 entrées par source. Les sources doivent être fiables et autorisées; le serveur effectue des requêtes sortantes. Ne pas utiliser de sources privées ou internes.

La playlist principale, les identifiants, Caddy et la base sont conservés. Les nouvelles listes commencent vides. La suppression d'une liste ne supprime pas ses chaînes. La suppression d'une chaîne du catalogue la retire de toutes les listes; une source GitHub peut la réimporter. Surveillance et sauvegarde quotidienne héritées de V1.1. Les délais dépendent des sources. Les contrôles HLS ne garantissent pas la lecture vidéo.

Retour arrière : `sudo bash rollback-v12.sh /root/iptv-v11-XXXXXXXX` (remplacer par le chemin affiché). Restaure le code V1.1, conserve la base et les modifications de chaînes; les tables V1.2 sont ignorées. La copie SQLite initiale reste disponible pour restauration manuelle si nécessaire (une restauration intégrale perdrait les changements ultérieurs). Ne jamais publier les sauvegardes ou le fichier env sur GitHub.

Tests locaux : syntaxe Python/Bash, routes de création, affectation, lecture redirigée, jetons, désactivation, suppression et synchronisation simulée. Pas de déploiement ni de test de lecture réelle sur VPS.
