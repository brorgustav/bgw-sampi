# Sourced by the login shell on Raspberry Pi OS.
if [ -t 0 ] && [ "$(id -u)" = 1000 ] && [ ! -e "$HOME/.sampi-installed" ]; then
    printf '\nInstall Sampi now? Internet access and sudo are required. [Y/n] '
    read -r sampi_answer
    case "$sampi_answer" in
        ''|y|Y|yes|YES)
            if (
                set -e
                if [ ! -e "$HOME/bgw-sampi" ]; then
                    stage=$(mktemp -d "$HOME/.sampi-stage.XXXXXX") || exit 1
                    tar -xzf /opt/sampi-source.tar.gz -C "$stage" || exit 1
                    mv -T "$stage" "$HOME/bgw-sampi" || exit 1
                fi
                cd "$HOME/bgw-sampi" || exit 1
                bash setup-pi.sh --non-interactive --tests quick || exit 1
                touch "$HOME/.sampi-installed"
            ); then
                export PATH="$HOME/.local/bin:$PATH"
                echo 'Ready. Run sampi-config to choose devices, then sampi.'
            else
                echo 'Setup did not finish. Check the network and log in again.'
            fi ;;
    esac
    unset sampi_answer
fi
