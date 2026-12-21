# Shows the Fedora 45 upgrade notice once per user, in interactive shells only.
case $- in
*i*) [ -t 1 ] && [ -n "$HOME" ] && /usr/libexec/aurora-release/fedora45-notice terminal || : ;;
esac
