#!/bin/bash
# This shell script deploys a new version to a server.

PROJ_DIR=WritersWorkbench

VENV=$PROJ_DIR
PA_DOMAIN="WritersWorkbench.pythonanywhere.com"
echo "Project dir = $PROJ_DIR"
echo "PA domain = $PA_DOMAIN"
echo "Virtual env = $VENV"

if [ -z "$WB_PA_PWD" ]
then
    echo "The PythonAnywhere password (WB_PA_PWD) must be set in the env."
    exit 1
else
    PA_PWD=$WB_PA_PWD
fi

PA_USER=$PROJ_DIR
echo "PA user = $PA_USER"
echo "PA password = $PA_PWD"

echo "SSHing to PythonAnywhere."
sshpass -p $PA_PWD ssh -o "StrictHostKeyChecking no" $PA_USER@ssh.pythonanywhere.com << EOF
    cd ~/$PROJ_DIR; PA_USER=$PA_USER PROJ_DIR=~/$PROJ_DIR VENV=$VENV PA_DOMAIN=$PA_DOMAIN ./rebuild.sh
EOF
