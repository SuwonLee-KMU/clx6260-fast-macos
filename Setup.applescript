on run
    set korean to (user locale of (system info)) starts with "ko"
    set titleText to "CLX-6260 Fast"
    set cancelText to my tr(korean, "취소", "Cancel")
    set setupCmd to "/usr/bin/python3 -EBs " & quoted form of POSIX path of (path to resource "install.py")
    try
        do shell script "/usr/bin/xcode-select -p >/dev/null && /usr/bin/python3 -EBs -c 'import sys; sys.exit(sys.version_info < (3,9))'"
    on error
        display alert titleText message (my tr(korean, "Apple 명령어 라인 도구와 Python 3.9 이상이 필요해요.", "Install Apple Command Line Tools with Python 3.9 or later."))
        return
    end try

    try
        do shell script "test -f \"$HOME/Library/LaunchAgents/local.clx6260.fast.plist\""
        set installed to true
    on error
        set installed to false
    end try
    if installed then
        set removeText to my tr(korean, "제거", "Remove")
        display dialog (my tr(korean, "이미 설치되어 있어요. CLX-6260 Fast를 제거할까요?", "CLX-6260 Fast is installed. Remove it?")) with title titleText buttons {cancelText, removeText} default button 1 cancel button 1
        try
            do shell script setupCmd & " remove"
            display alert titleText message (my tr(korean, "제거했어요.", "Removed."))
        on error errText
            display alert titleText message errText
        end try
        return
    end if

    set manual to my tr(korean, "주소 직접 입력", "Enter address")
    set installText to my tr(korean, "설치", "Install")
    try
        set options to paragraphs of (do shell script setupCmd & " find")
        set targetURI to manual
        if options is not {} and options is not {""} then
            set selected to choose from list (options & {manual}) with title titleText with prompt (my tr(korean, "프린터를 선택하세요.", "Choose your printer.")) default items {item 1 of options} OK button name installText cancel button name cancelText
            if selected is false then return
            set targetURI to item 1 of selected
        end if
        if targetURI is manual then
            set targetURI to text returned of (display dialog (my tr(korean, "프린터의 IP 주소나 호스트 이름을 입력하세요.", "Enter the printer IP address or hostname.")) default answer "" with title titleText buttons {cancelText, installText} default button 2 cancel button 1)
            if targetURI is "" then return
        end if
        do shell script setupCmd & " install -- " & quoted form of targetURI
        display alert titleText message (my tr(korean, "설치했어요. 인쇄 창에서 CLX-6260 Fast를 선택하세요.", "In the print dialog, choose CLX-6260 Fast."))
    on error errText number errNumber
        if errNumber is not -128 then display alert titleText message ((my tr(korean, "프린터 주소와 추가 권한을 확인하세요.", "Check the printer address and permission to add printers.")) & return & errText)
    end try
end run

on tr(korean, koString, enString)
    if korean then return koString
    return enString
end tr
