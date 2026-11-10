"""Pad existing claimed lot numbers to 4 digits (112 -> 0112) to match the roster,
and load a starting list of nickname groups (editable in Admin -> Nickname groups)."""
from django.db import migrations

NICKNAMES = """
Abigail, Abby, Abbie, Gail | Albert, Al, Bert | Alexander, Alex, Al, Xander, Sandy | Alexandra, Alex, Alexa, Sandra, Sandy
Alfred, Al, Alf, Fred | Allison, Alison, Ali, Allie | Andrew, Andy, Drew | Angela, Angie | Anthony, Tony
Arthur, Art | Barbara, Barb, Barbie, Babs | Benjamin, Ben, Benny | Bernard, Bernie | Beverly, Bev
Bradley, Brad | Bradford, Brad | Brenda, Bren | Bryan, Brian | Calvin, Cal | Candace, Candice, Candy
Carol, Carole, Carrie | Caroline, Carolyn, Carrie, Carol | Catherine, Katherine, Kathryn, Cathy, Kathy, Kate, Katie, Kat, Cat, Kay
Charles, Charlie, Chuck, Chas, Chip | Christine, Christina, Chris, Chrissy, Tina | Christopher, Chris, Kit
Clifford, Cliff | Constance, Connie | Cynthia, Cindy | Daniel, Dan, Danny | Danielle, Dani | David, Dave, Davy
Deborah, Debra, Debbie, Debby, Deb | Dennis, Denny | Diana, Diane, Di | Dolores, Deloris, Dee | Dominic, Dom
Donald, Don, Donnie | Donna, Donnie | Dorothy, Dot, Dottie, Dotty | Douglas, Doug | Edward, Ed, Eddie, Ted, Ned
Edwin, Ed | Elizabeth, Liz, Lizzie, Beth, Betty, Betsy, Eliza, Libby | Eleanor, Ellie, Nell | Emily, Em, Emmy
Eugene, Gene | Francis, Frank | Frances, Fran, Frannie | Franklin, Frank | Frederick, Fred, Freddie | Gerald, Gerry, Jerry
Geraldine, Gerry, Geri | Gregory, Greg | Harold, Hal, Harry | Henry, Hank, Harry | Herbert, Herb, Bert
Jacob, Jake | Jacqueline, Jackie, Jacquie | James, Jim, Jimmy, Jamie | Janet, Jan | Janice, Jan | Jeffrey, Geoffrey, Jeff
Jennifer, Jenny, Jen, Jenn | Jessica, Jess, Jessie | Joan, Joanie | Joanne, JoAnne, Jo | John, Jack, Johnny, Jon
Jonathan, Jonathon, Jon, Johnny | Joseph, Joe, Joey | Josephine, Jo, Josie | Joshua, Josh | Judith, Judy
Julia, Julie | Katherine, Kathryn, Catherine, Kate, Katie, Kathy | Kenneth, Ken, Kenny | Kimberly, Kim, Kimmy
Lawrence, Laurence, Larry | Leonard, Len, Lenny, Leo | Leslie, Les | Linda, Lindy | Lorraine, Lori | Louis, Lou
Louise, Lou | Margaret, Maggie, Meg, Peggy, Peg, Marge, Margie, Greta | Marilyn, Mary | Matthew, Matt
Melissa, Mel, Missy, Lisa | Michael, Mike, Mikey, Mick, Mickey | Michelle, Shelly, Shelley, Mich | Nathaniel, Nathan, Nate, Nat
Nicholas, Nick, Nicky | Nicole, Nicky, Nikki | Pamela, Pam | Patricia, Pat, Patty, Patti, Trish, Tricia | Patrick, Pat
Peter, Pete | Philip, Phillip, Phil | Phyllis, Phyl | Rebecca, Becky, Becca | Raymond, Ray | Richard, Rich, Rick, Ricky, Dick
Robert, Rob, Robbie, Bob, Bobby, Bert | Roberta, Bobbie | Rodney, Rod | Ronald, Ron, Ronnie | Russell, Russ
Samuel, Sam, Sammy | Samantha, Sam | Sandra, Sandy | Sharon, Shari | Stanley, Stan | Stephanie, Steph | Stephen, Steven, Steve
Susan, Sue, Susie, Suzy | Suzanne, Susanne, Sue, Suzy | Teresa, Theresa, Terri, Terry, Tess | Terrance, Terrence, Terry
Theodore, Ted, Teddy, Theo | Thomas, Tom, Tommy | Timothy, Tim, Timmy | Tobias, Toby | Valerie, Val | Victoria, Vicki, Vicky, Tori
Vincent, Vince | Virginia, Ginny, Ginnie | Walter, Walt | William, Will, Bill, Billy, Willy, Liam | Zachary, Zach, Zack
"""


def forwards(apps, schema_editor):
    Lot = apps.get_model("core", "Lot")
    for lot in Lot.objects.all():
        n = lot.number.strip().upper().replace(" ", "")
        if n.isdigit():
            n = n.zfill(4)
        if n != lot.number:
            if Lot.objects.filter(member_id=lot.member_id, number=n).exists():
                lot.delete()
            else:
                lot.number = n
                lot.save(update_fields=["number"])
    NicknameGroup = apps.get_model("core", "NicknameGroup")
    for group in NICKNAMES.replace("\n", "|").split("|"):
        group = ", ".join(n.strip() for n in group.split(",") if n.strip())
        if group:
            NicknameGroup.objects.get_or_create(names=group)


class Migration(migrations.Migration):
    dependencies = [("core", "0002_roster")]
    operations = [migrations.RunPython(forwards, migrations.RunPython.noop)]
