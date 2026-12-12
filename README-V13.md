# IPTV Manager Pro V1.3
Mise à jour de la V1.2 fournie précédemment. Ne pas relancer install.sh.

Copier app.py, relay.py, update-v13.sh, rollback-v13.sh et ce fichier à la racine du dépôt. Sur le VPS :
```
cd ~/iptv-manager-pro
git pull --ff-only origin main
sudo bash update-v13.sh
sudo systemctl is-active iptv-manager
curl -fsS https://tv.techservicespro.xyz/health
```
Le script installe ffmpeg et proxychains4 via apt. Il sauvegarde le code, la configuration et SQLite avant remplacement. Retour : `sudo bash rollback-v13.sh /root/iptv-v12-XXXXXXXX` (chemin exact affiché). La base actuelle est conservée.

## Utilisation
Connexion et trafic : ajouter un proxy HTTP CONNECT ou SOCKS5 avec IPv4 publique, port et éventuellement identifiants (sans espaces ni #). Tester IP. Dans la liste des chaînes, Connexion : Direct (défaut), Relais VPS ou Proxy externe. Pour un relais, sélectionner une source directe autorisée et confirmer les droits. Les flux HLS/DASH/TS clairs sont remultiplexés en MPEG-TS sans transcodage ; codecs et lecteur doivent être compatibles. Aucun contournement DRM. Quatre sessions simultanées, une par lecteur, démarrage à la demande, arrêt à la déconnexion ou après absence de données (20 s environ). Secours essayé avant le premier octet uniquement. Les URL et les identifiants ne doivent jamais être publiés sur GitHub.

Les compteurs mesurent les octets produits par le relais (pas les octets réellement reçus par le lecteur ni le trafic total du VPS). UTC. Les tests périodiques hérités de V1.2 restent directs et ne vérifient pas la route proxy. Les proxys sont testés manuellement. Identifiants en SQLite en clair, accès fichier restreint à l'utilisateur système et root ; sauvegardes sensibles. Pas de chiffrement au repos. Interface administrateur uniquement. Ne saisir que des sources et proxys de confiance : pas de protection SSRF exhaustive dans le moteur hérité. Ne pas exposer le port 8000. Les flux en cours ne sont pas révoqués immédiatement par rotation de jeton.

Tests locaux : syntaxe Python/Bash et import FastAPI. Pas de validation réelle proxy, FFmpeg, VPS ou IPTV Smarters. Vérifier d'abord une source autorisée non protégée. Les erreurs après début de réponse peuvent apparaître comme une lecture vide dans le lecteur.
