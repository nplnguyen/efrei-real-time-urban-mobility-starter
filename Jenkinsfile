// Pipeline CI/CD — Real-Time Urban Mobility Intelligence
// Checkout -> Préparation -> Tests -> SonarQube + Quality Gate -> Build -> Docker Hub -> Déploiement K3s -> Vérification
pipeline {
    agent any

    options {
        timestamps()
        disableConcurrentBuilds()
        buildDiscarder(logRotator(numToKeepStr: '15'))
        timeout(time: 60, unit: 'MINUTES')
    }

    // Jenkins tourne dans la VM (pas d'URL publique pour un webhook GitHub) : scrutation du dépôt.
    triggers {
        pollSCM('H/2 * * * *')
    }

    environment {
        REGISTRY_USER = "${env.DOCKERHUB_USER ?: 'nplnguyen'}"
        API_IMAGE = "${REGISTRY_USER}/mobility-api"
        ETL_IMAGE = "${REGISTRY_USER}/mobility-etl"
        DASHBOARD_IMAGE = "${REGISTRY_USER}/mobility-dashboard"
        K8S_NAMESPACE = 'mobility'
        UV_CACHE_DIR = "${env.JENKINS_HOME}/.cache/uv"
    }

    stages {
        stage('Checkout') {
            steps {
                checkout scm
                script {
                    env.GIT_SHORT = sh(script: 'git rev-parse --short=7 HEAD', returnStdout: true).trim()
                    env.IMAGE_TAG = "${env.BUILD_NUMBER}-${env.GIT_SHORT}"
                    currentBuild.displayName = "#${env.BUILD_NUMBER} (${env.GIT_SHORT})"
                }
                sh 'git log -1 --pretty="Commit %h par %an : %s"'
            }
        }

        stage('Préparation') {
            steps {
                sh '''
                    uv venv --python 3.11 --clear .venv
                    . .venv/bin/activate
                    uv pip install -r requirements-dev.txt
                    python --version
                '''
            }
        }

        stage('Tests') {
            steps {
                sh '''
                    . .venv/bin/activate
                    mkdir -p reports
                    pytest --cov --cov-config=.coveragerc \
                        --cov-report=xml:reports/coverage.xml \
                        --cov-report=term \
                        --cov-fail-under=80 \
                        --junitxml=reports/junit.xml
                '''
            }
            post {
                always {
                    junit allowEmptyResults: true, testResults: 'reports/junit.xml'
                    archiveArtifacts allowEmptyArchive: true, artifacts: 'reports/*.xml'
                }
            }
        }

        stage('Analyse SonarQube') {
            steps {
                withSonarQubeEnv('SonarQube') {
                    sh 'sonar-scanner -Dsonar.projectVersion=${IMAGE_TAG}'
                }
            }
        }

        stage('Quality Gate') {
            steps {
                timeout(time: 10, unit: 'MINUTES') {
                    // Échec du Quality Gate => le pipeline s'arrête : rien n'est construit ni déployé.
                    waitForQualityGate abortPipeline: true
                }
            }
        }

        stage('Build Docker') {
            steps {
                sh '''
                    docker build -f backend/Dockerfile --build-arg APP_VERSION=${IMAGE_TAG} \
                        -t ${API_IMAGE}:${IMAGE_TAG} -t ${API_IMAGE}:latest .
                    docker build -f data_pipeline/Dockerfile \
                        -t ${ETL_IMAGE}:${IMAGE_TAG} -t ${ETL_IMAGE}:latest .
                    docker build -f frontend/Dockerfile \
                        -t ${DASHBOARD_IMAGE}:${IMAGE_TAG} -t ${DASHBOARD_IMAGE}:latest .
                    docker image ls | grep mobility-
                '''
            }
        }

        stage('Publication Docker Hub') {
            steps {
                withCredentials([usernamePassword(credentialsId: 'dockerhub',
                        usernameVariable: 'DH_USER', passwordVariable: 'DH_TOKEN')]) {
                    sh '''
                        echo "$DH_TOKEN" | docker login -u "$DH_USER" --password-stdin
                        for image in ${API_IMAGE} ${ETL_IMAGE} ${DASHBOARD_IMAGE}; do
                            docker push ${image}:${IMAGE_TAG}
                            docker push ${image}:latest
                        done
                    '''
                }
            }
            post {
                always {
                    sh 'docker logout || true'
                }
            }
        }

        stage('Déploiement Kubernetes') {
            steps {
                withCredentials([file(credentialsId: 'kubeconfig', variable: 'KUBECONFIG')]) {
                    sh 'bash scripts/deploy.sh "${IMAGE_TAG}"'
                }
            }
        }

        stage('Vérification') {
            steps {
                withCredentials([file(credentialsId: 'kubeconfig', variable: 'KUBECONFIG')]) {
                    sh 'bash scripts/verify.sh'
                }
            }
        }
    }

    post {
        success {
            echo "Version ${env.IMAGE_TAG} déployée : dashboard http://${env.VM_IP}:30080 — API http://${env.VM_IP}:30081/docs"
        }
        failure {
            echo 'Pipeline en échec : consulter l\'étape en rouge (le déploiement n\'a pas eu lieu si l\'échec précède cette étape).'
        }
        always {
            sh 'docker image prune -f || true'
        }
    }
}
