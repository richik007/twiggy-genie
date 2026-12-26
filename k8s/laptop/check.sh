#!/bin/sh
# Orders food through the cluster's own Twiggy (and cancels it), to see that everything works together.
# Run from the project's folder:  sh k8s/laptop/check.sh
set -e
kubectl -n twiggy port-forward service/twiggy 18000:80 > /dev/null &
trap "kill $!" EXIT    # close the door again, whatever happens
sleep 3
cd backend
python -m scripts.check_mcp http://127.0.0.1:18000
