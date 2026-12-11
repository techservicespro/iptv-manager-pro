# IPTV Manager Pro — version initiale

Serveur personnel de playlists pour sources autorisées. Redirections HTTP, pas de relais vidéo ni de contournement DRM. Les pages compatibles yt-dlp sont résolues à la demande, cache 120 secondes. Les flux directs sont redirigés sans contrôle de lecture. Le secours direct est utilisé si l'extraction échoue, pas si le lecteur échoue après redirection. Pas de surveillance périodique, ni de transcodage, ni de garantie de compatibilité IPTV Smarters. EPG externe facultatif.

## Installation sur VPS Ubuntu 24.04 neuf
1. Créer un dépôt GitHub `iptv-manager-pro`, téléverser les fichiers de cette archive (pas le dossier parent). Aucun secret dans GitHub. Pour un dépôt privé, configurer une clé de déploiement en lecture seule.
2. Commander un VPS, conserver l'adresse IPv4 et configurer l'accès SSH. Depuis PowerShell : `ssh ubuntu@IP_DU_VPS` (adapter le compte fourni par l'hébergeur).
3. Créer un enregistrement DNS A pour un domaine ou sous-domaine pointant vers le VPS. Autoriser TCP 22 (si possible limité à votre IP), 80 et 443 dans le pare-feu. Ne pas exposer 8000.
4. `sudo apt update && sudo apt install -y git`
5. `git clone https://github.com/VOTRE_COMPTE/iptv-manager-pro.git`
6. `cd iptv-manager-pro && sudo bash install.sh` (écrase la configuration Caddy : uniquement sur VPS neuf dédié). Entrer le nom DNS, sans https. Conserver les secrets affichés dans un gestionnaire de mots de passe. Ne jamais les publier.
7. Ouvrir https://VOTRE_DOMAINE ; utilisateur admin, mot de passe ADMIN_PASSWORD. Ajouter une chaîne directe autorisée, puis tester dans VLC (Média > Ouvrir un flux réseau). Copier l'adresse playlist dans IPTV Smarters (Load Your Playlist or File/URL > M3U URL). Garder l'adresse privée.

## Sources à essayer si autorisées
- GABON 24 : https://www.youtube.com/channel/UC7E__Dp9FSIgt6iMa5_uvlw/live (type Web).
- EMCI TV : https://www.dailymotion.com/video/x8azdkm (type Web).
- GABON 1ère : https://gabontelevisions.ga/direct (type Web, compatibilité non confirmée).
- Évangile TV : renseigner un flux direct officiel valide.

Les sources ne sont pas préchargées car leur disponibilité et les droits de redistribution ne sont pas vérifiés. Ne pas utiliser de cookies, proxy ou autres moyens pour contourner des restrictions. Les flux nécessitant des en-têtes spécifiques ou des pistes séparées peuvent échouer.

## Maintenance
`sudo systemctl status iptv-manager caddy` ; `sudo journalctl -u iptv-manager -n 50` ; `sudo /opt/iptv-manager/.venv/bin/pip install -U yt-dlp` puis `sudo systemctl restart iptv-manager`.
Sauvegarder `/var/lib/iptv/channels.db` (arrêter brièvement le service avant copie) et `/etc/iptv-manager.env` dans un emplacement privé. Pour EPG, ajouter `EPG_URL=https://...` (XMLTV autorisé) au fichier env et redémarrer. Pour changer le jeton ou mot de passe, modifier le fichier env et redémarrer. Pour mettre à jour le code : git pull puis sudo bash install.sh avec le même domaine.
